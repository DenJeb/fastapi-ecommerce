import asyncio
import datetime
import decimal

import pytest
import sqlalchemy
import sqlalchemy.ext.asyncio
import sqlalchemy.pool

import app.core.config
import app.core.exceptions
import app.core.time
import app.db.session
import app.modules.auth.models as auth_models
import app.modules.cart.models as cart_models
import app.modules.cart.service as cart_service
import app.modules.catalog.models as catalog_models
import app.modules.checkout.service as checkout_service
import app.modules.inventory.service as inventory_service
import app.modules.orders.models as order_models
import app.modules.orders.repository as order_repository
import app.modules.orders.service as order_service
import app.modules.orders.timeout as order_timeout
import app.modules.payments.models as payment_models
import app.modules.payments.repository as payment_repository
import app.modules.payments.schemas as payment_schemas
import app.modules.payments.service as payment_service


async def _create_user(factory, suffix: str) -> int:
    async with factory() as session:
        user = auth_models.User(
            email=f"{suffix}@example.com",
            username=f"user_{suffix}",
            password_hash="not-used",
        )
        session.add(user)
        await session.commit()
        return user.id


async def _create_variant(factory, suffix: str) -> int:
    async with factory() as session:
        category = catalog_models.Category(
            name=f"Category {suffix}", slug=f"category-{suffix}"
        )
        session.add(category)
        await session.flush()

        product = catalog_models.Product(
            category_id=category.id,
            name=f"Product {suffix}",
            slug=f"product-{suffix}",
            status=catalog_models.ProductStatus.ACTIVE,
        )
        session.add(product)
        await session.flush()

        variant = catalog_models.ProductVariant(
            product_id=product.id,
            sku=f"SKU-{suffix}",
            name="Default",
            price=decimal.Decimal("10.00"),
        )
        session.add(variant)
        await session.commit()
        return variant.id


async def _create_order_with_payment(factory, suffix: str) -> tuple[int, int, int]:
    user_id = await _create_user(factory, suffix)
    variant_id = await _create_variant(factory, suffix)

    async with factory() as session:
        await inventory_service.InventoryService(session).adjust(
            variant_id, 5, reason="Initial stock"
        )

    async with factory() as session:
        await cart_service.CartService(session).add_item(
            user_id, variant_id, 1
        )

    async with factory() as session:
        order, created = await checkout_service.CheckoutService(
            session
        ).create_order(user_id, None)
    assert created is True

    async with factory() as session:
        payment, created = await payment_service.PaymentService(
            session
        ).create_payment(user_id, order.id)
    assert created is True

    return user_id, order.id, payment.id


def _run(action):
    async def main():
        engine = sqlalchemy.ext.asyncio.create_async_engine(
            app.db.session.database_url,
            poolclass=sqlalchemy.pool.NullPool,
        )
        factory = sqlalchemy.ext.asyncio.async_sessionmaker(
            engine,
            expire_on_commit=False,
        )
        try:
            return await action(factory)
        finally:
            await engine.dispose()

    return asyncio.run(main())


def test_add_item_same_sku_is_atomic_under_concurrency():
    async def scenario(factory):
        user_id = await _create_user(factory, "cart")
        variant_id = await _create_variant(factory, "cart")

        async def add_once():
            async with factory() as session:
                service = cart_service.CartService(session)
                await service.add_item(user_id, variant_id, 1)

        await asyncio.gather(add_once(), add_once())

        async with factory() as session:
            result = await session.execute(
                sqlalchemy.select(cart_models.CartItem).where(
                    cart_models.CartItem.variant_id == variant_id
                )
            )
            items = list(result.scalars().all())

        assert len(items) == 1
        assert items[0].quantity == 2

    _run(scenario)


def test_create_order_with_same_key_is_atomic_under_concurrency():
    async def scenario(factory):
        user_id = await _create_user(factory, "checkout")
        variant_id = await _create_variant(factory, "checkout")

        async with factory() as session:
            await inventory_service.InventoryService(session).adjust(
                variant_id, 5, reason="Initial stock"
            )

        async with factory() as session:
            await cart_service.CartService(session).add_item(
                user_id, variant_id, 2
            )

        async def create_once():
            async with factory() as session:
                service = checkout_service.CheckoutService(session)
                return await service.create_order(user_id, "checkout-key-1")

        (order_a, created_a), (order_b, created_b) = await asyncio.gather(
            create_once(), create_once()
        )

        assert order_a.id == order_b.id
        assert sorted([created_a, created_b]) == [False, True]

        async with factory() as session:
            order_count = await session.scalar(
                sqlalchemy.select(sqlalchemy.func.count())
                .select_from(order_models.Order)
            )
            assert order_count == 1

        async with factory() as session:
            inventory = await inventory_service.InventoryService(
                session
            ).get_inventory(variant_id)
            assert inventory.on_hand == 5
            assert inventory.reserved == 2

        async with factory() as session:
            cart = await cart_service.CartService(session).get_or_create(
                user_id
            )
            assert cart.items == []

    _run(scenario)


def test_order_lock_refreshes_status_after_concurrent_cancel():
    async def scenario(factory):
        user_id, order_id, payment_id = await _create_order_with_payment(
            factory, "payrefresh"
        )

        async with factory() as session_b:
            # 先加载 Payment，触发 Payment.order 的 selectin 预加载。
            loaded_payment = await payment_repository.PaymentRepository(
                session_b
            ).get_by_id_for_update(payment_id)
            assert loaded_payment is not None
            assert (
                loaded_payment.order.status
                == order_models.OrderStatus.PENDING_PAYMENT
            )

            async with factory() as session_a:
                await order_service.OrderService(session_a).cancel_order(
                    user_id, order_id
                )

            loaded_order = await order_repository.OrderRepository(
                session_b
            ).get_by_id_for_update(order_id)

            assert loaded_order is not None
            assert loaded_order.status == order_models.OrderStatus.CANCELLED

    _run(scenario)


def test_cancelled_order_cannot_be_paid_when_items_have_no_variant():
    async def scenario(factory):
        user_id, order_id, payment_id = await _create_order_with_payment(
            factory, "paynull"
        )

        # 模拟 SKU 删除后 order_items.variant_id 为 NULL 的持久化状态；
        # schema 允许该状态，这里直接设置，避免依赖 variant 删除的级联细节。
        async with factory() as session:
            order_item = await session.scalar(
                sqlalchemy.select(order_models.OrderItem).where(
                    order_models.OrderItem.order_id == order_id
                )
            )
            assert order_item is not None
            order_item.variant_id = None
            await session.commit()

        async with factory() as session_b:
            loaded_payment = await payment_repository.PaymentRepository(
                session_b
            ).get_by_id_for_update(payment_id)
            assert loaded_payment is not None
            assert (
                loaded_payment.order.status
                == order_models.OrderStatus.PENDING_PAYMENT
            )

            async with factory() as session_a:
                await order_service.OrderService(session_a).cancel_order(
                    user_id, order_id
                )

            with pytest.raises(
                app.core.exceptions.ConflictException
            ) as exc_info:
                await payment_service.PaymentService(
                    session_b
                ).simulate_result(
                    user_id,
                    False,
                    payment_id,
                    payment_schemas.PaymentResult.SUCCESS,
                )

            assert exc_info.value.code == "ORDER_NOT_PAYABLE"

        async with factory() as session:
            reloaded_order = await session.get(
                order_models.Order, order_id
            )
            reloaded_payment = await session.get(
                payment_models.Payment, payment_id
            )
            assert reloaded_order is not None
            assert reloaded_order.status == order_models.OrderStatus.CANCELLED
            assert reloaded_payment is not None
            assert (
                reloaded_payment.status
                == payment_models.PaymentStatus.PENDING
            )

    _run(scenario)


def test_timeout_cancels_expired_order_and_releases_inventory():
    async def scenario(factory):
        _, order_id, payment_id = await _create_order_with_payment(
            factory, "timeout"
        )
        timeout_minutes = (
            app.core.config.settings.order_payment_timeout_minutes
        )

        async with factory() as session:
            order = await session.get(order_models.Order, order_id)
            assert order is not None
            order.created_at = (
                app.core.time.utc_now()
                - datetime.timedelta(minutes=timeout_minutes + 1)
            )
            await session.commit()

        assert await order_timeout.cancel_expired_orders() == 1
        assert await order_timeout.cancel_expired_orders() == 0

        async with factory() as session:
            order = await session.get(order_models.Order, order_id)
            assert order is not None
            assert order.status == order_models.OrderStatus.CANCELLED
            assert order.cancelled_at is not None

            timeout_events = [
                event
                for event in order.events
                if event.reason == "支付超时"
            ]
            assert len(timeout_events) == 1
            assert timeout_events[0].actor_user_id is None

            variant_id = order.items[0].variant_id
            assert variant_id is not None
            inventory = await inventory_service.InventoryService(
                session
            ).get_inventory(variant_id)
            assert inventory.on_hand == 5
            assert inventory.reserved == 0

            payment = await session.get(
                payment_models.Payment, payment_id
            )
            assert payment is not None
            assert (
                payment.status == payment_models.PaymentStatus.PENDING
            )

    _run(scenario)


def test_timeout_does_not_cancel_paid_order():
    async def scenario(factory):
        user_id, order_id, payment_id = await _create_order_with_payment(
            factory, "timeoutpaid"
        )
        timeout_minutes = (
            app.core.config.settings.order_payment_timeout_minutes
        )

        async with factory() as session:
            await payment_service.PaymentService(session).simulate_result(
                user_id,
                False,
                payment_id,
                payment_schemas.PaymentResult.SUCCESS,
            )

        async with factory() as session:
            order = await session.get(order_models.Order, order_id)
            assert order is not None
            order.created_at = (
                app.core.time.utc_now()
                - datetime.timedelta(minutes=timeout_minutes + 1)
            )
            await session.commit()

        assert await order_timeout.cancel_expired_orders() == 0

        async with factory() as session:
            order = await session.get(order_models.Order, order_id)
            payment = await session.get(
                payment_models.Payment, payment_id
            )
            assert order is not None
            assert order.status == order_models.OrderStatus.PAID
            assert payment is not None
            assert (
                payment.status == payment_models.PaymentStatus.SUCCEEDED
            )

    _run(scenario)


def test_timeout_and_payment_success_only_one_wins():
    async def scenario(factory):
        user_id, order_id, payment_id = await _create_order_with_payment(
            factory, "timeoutrace"
        )
        timeout_minutes = (
            app.core.config.settings.order_payment_timeout_minutes
        )
        cutoff = app.core.time.utc_now() - datetime.timedelta(
            minutes=timeout_minutes
        )

        async with factory() as session:
            order = await session.get(order_models.Order, order_id)
            assert order is not None
            order.created_at = cutoff - datetime.timedelta(minutes=1)
            await session.commit()

        async def cancel_once():
            async with factory() as session:
                try:
                    return await order_service.OrderService(
                        session
                    ).cancel_expired_order(order_id, cutoff)
                except app.core.exceptions.ConflictException:
                    return False

        async def pay_once():
            async with factory() as session:
                try:
                    await payment_service.PaymentService(
                        session
                    ).simulate_result(
                        user_id,
                        False,
                        payment_id,
                        payment_schemas.PaymentResult.SUCCESS,
                    )
                    return True
                except app.core.exceptions.ConflictException:
                    return False

        results = await asyncio.gather(cancel_once(), pay_once())
        assert sorted(results) == [False, True]

        async with factory() as session:
            order = await session.get(order_models.Order, order_id)
            payment = await session.get(
                payment_models.Payment, payment_id
            )
            assert order is not None
            assert payment is not None

            if order.status == order_models.OrderStatus.PAID:
                assert (
                    payment.status
                    == payment_models.PaymentStatus.SUCCEEDED
                )
                expected_on_hand = 4
            else:
                assert order.status == order_models.OrderStatus.CANCELLED
                assert (
                    payment.status
                    == payment_models.PaymentStatus.PENDING
                )
                expected_on_hand = 5

            variant_id = order.items[0].variant_id
            assert variant_id is not None
            inventory = await inventory_service.InventoryService(
                session
            ).get_inventory(variant_id)
            assert inventory.on_hand == expected_on_hand
            assert inventory.reserved == 0

    _run(scenario)
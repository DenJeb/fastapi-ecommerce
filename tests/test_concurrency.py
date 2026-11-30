import asyncio
import decimal

import sqlalchemy
import sqlalchemy.ext.asyncio
import sqlalchemy.pool

import app.db.session
import app.modules.auth.models as auth_models
import app.modules.cart.models as cart_models
import app.modules.cart.service as cart_service
import app.modules.catalog.models as catalog_models
import app.modules.checkout.service as checkout_service
import app.modules.inventory.service as inventory_service
import app.modules.orders.models as order_models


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
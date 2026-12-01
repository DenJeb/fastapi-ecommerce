import datetime

import sqlalchemy.ext.asyncio

import app.core.exceptions
import app.core.time
import app.modules.inventory.service
import app.modules.orders.models as order_models
import app.modules.orders.repository


class OrderService:
    def __init__(self, session: sqlalchemy.ext.asyncio.AsyncSession):
        self.session = session
        self.repository = app.modules.orders.repository.OrderRepository(session)
        self.inventory_service = app.modules.inventory.service.InventoryService(session)

    async def list_user_orders(
        self,
        user_id: int,
        page: int,
        page_size: int,
    ) -> tuple[list[order_models.Order], int]:
        return await self.repository.list_by_user(user_id, page, page_size)

    async def list_all_orders(
        self,
        page: int,
        page_size: int,
        status: order_models.OrderStatus | None = None,
    ) -> tuple[list[order_models.Order], int]:
        return await self.repository.list_all(page, page_size, status)

    async def get_user_order(
        self,
        user_id: int,
        order_id: int,
    ) -> order_models.Order:
        order = await self.repository.get_by_id(order_id)
        if order is None or order.user_id != user_id:
            raise app.core.exceptions.ResourceNotFoundException(
                "订单不存在。"
            )
        return order

    async def get_admin_order(self, order_id: int) -> order_models.Order:
        order = await self.repository.get_by_id(order_id)
        if order is None:
            raise app.core.exceptions.ResourceNotFoundException(
                "订单不存在。"
            )
        return order

    async def cancel_order(
        self,
        user_id: int,
        order_id: int,
    ) -> order_models.Order:
        order = await self.repository.get_by_id_for_update(order_id)
        if order is None or order.user_id != user_id:
            raise app.core.exceptions.ResourceNotFoundException(
                "订单不存在。"
            )

        # 重复取消按幂等成功处理，不再重复释放库存
        if order.status == order_models.OrderStatus.CANCELLED:
            return order

        if order.status != order_models.OrderStatus.PENDING_PAYMENT:
            raise app.core.exceptions.ConflictException(
                message="只有待支付订单可以取消。",
                code="ORDER_NOT_CANCELLABLE",
            )

        await self._cancel_locked_order(
            order,
            actor_user_id=user_id,
            reason="用户取消订单",
        )
        await self.session.commit()
        return order

    async def cancel_expired_order(
        self,
        order_id: int,
        cutoff: datetime.datetime,
    ) -> bool:
        order = await self.repository.get_by_id_for_update(order_id)
        if (
            order is None
            or order.status != order_models.OrderStatus.PENDING_PAYMENT
            or order.created_at >= cutoff
        ):
            return False

        await self._cancel_locked_order(
            order,
            actor_user_id=None,
            reason="支付超时",
        )
        await self.session.commit()
        return True

    async def _cancel_locked_order(
        self,
        order: order_models.Order,
        *,
        actor_user_id: int | None,
        reason: str,
    ) -> None:
        items = sorted(
            (
                item
                for item in order.items
                if item.variant_id is not None
            ),
            key=lambda item: item.variant_id,
        )

        try:
            for item in items:
                await self.inventory_service.release(
                    item.variant_id,
                    item.quantity,
                    order_id=order.id,
                    commit=False,
                )
        except Exception:
            await self.session.rollback()
            raise

        from_status = order.status
        order.status = order_models.OrderStatus.CANCELLED
        order.cancelled_at = app.core.time.utc_now()
        order.events.append(
            order_models.OrderEvent(
                from_status=from_status,
                to_status=order_models.OrderStatus.CANCELLED,
                actor_user_id=actor_user_id,
                reason=reason,
            )
        )

    async def fulfill_order(
        self,
        order_id: int,
        actor_user_id: int | None = None,
    ) -> order_models.Order:
        order = await self.repository.get_by_id_for_update(order_id)
        if order is None:
            raise app.core.exceptions.ResourceNotFoundException(
                "订单不存在。"
            )

        # 重复发货按幂等成功处理
        if order.status == order_models.OrderStatus.FULFILLED:
            return order

        if order.status != order_models.OrderStatus.PAID:
            raise app.core.exceptions.ConflictException(
                message="只有已支付订单可以发货",
                code="ORDER_NOT_FULFILLABLE",
            )

        from_status = order.status
        order.status = order_models.OrderStatus.FULFILLED
        order.events.append(
            order_models.OrderEvent(
                from_status=from_status,
                to_status=order_models.OrderStatus.FULFILLED,
                actor_user_id=actor_user_id,
                reason="订单已发货",
            )
        )
        await self.session.commit()
        return order
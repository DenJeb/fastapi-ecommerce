import uuid

import sqlalchemy.exc
import sqlalchemy.ext.asyncio

import app.core.config
import app.core.exceptions
import app.modules.inventory.service
import app.modules.orders.models as order_models
import app.modules.orders.repository
import app.modules.payments.models as payment_models
import app.modules.payments.repository
import app.modules.payments.schemas as payment_schemas


class PaymentService:
    def __init__(self, session: sqlalchemy.ext.asyncio.AsyncSession):
        self.session = session
        self.repository = app.modules.payments.repository.PaymentRepository(session)
        self.order_repository = app.modules.orders.repository.OrderRepository(session)
        self.inventory_service = app.modules.inventory.service.InventoryService(session)

    async def create_payment(
        self,
        user_id: int,
        order_id: int,
    ) -> tuple[payment_models.Payment, bool]:
        order = await self.order_repository.get_by_id_for_update(order_id)
        if order is None or order.user_id != user_id:
            raise app.core.exceptions.ResourceNotFoundException(
                "Order does not exist."
            )

        if order.status != order_models.OrderStatus.PENDING_PAYMENT:
            raise app.core.exceptions.ConflictException(
                message="Order is not payable.",
                code="ORDER_NOT_PAYABLE",
            )

        existing = await self.repository.get_pending_by_order_id(order.id)
        if existing is not None:
            return existing, False

        payment = payment_models.Payment(
            order_id=order.id,
            payment_no=self._generate_payment_no(),
            method=payment_models.PaymentMethod.MOCK,
            status=payment_models.PaymentStatus.PENDING,
            amount=order.total_amount,
        )
        self.repository.add(payment)

        try:
            await self.session.commit()
        except sqlalchemy.exc.IntegrityError:
            await self.session.rollback()
            existing = await self.repository.get_pending_by_order_id(order_id)
            if existing is not None:
                return existing, False
            raise

        return payment, True

    async def simulate_result(
        self,
        user_id: int,
        is_admin: bool,
        payment_id: int,
        result: payment_schemas.PaymentResult,
    ) -> payment_models.Payment:
        if app.core.config.settings.environment not in {"development", "test"}:
            raise app.core.exceptions.ForbiddenException(
                message="Simulated payments are disabled.",
                code="SIMULATED_PAYMENT_DISABLED",
            )

        payment = await self.repository.get_by_id_for_update(payment_id)
        if payment is None:
            raise app.core.exceptions.ResourceNotFoundException(
                "Payment does not exist."
            )

        order = await self.order_repository.get_by_id_for_update(
            payment.order_id
        )
        if order is None:
            raise app.core.exceptions.ResourceNotFoundException(
                "Order does not exist."
            )

        if order.user_id != user_id and not is_admin:
            raise app.core.exceptions.ResourceNotFoundException(
                "Payment does not exist."
            )

        if payment.status == payment_models.PaymentStatus.SUCCEEDED:
            if result == payment_schemas.PaymentResult.SUCCESS:
                return payment
            raise app.core.exceptions.ConflictException(
                message="Payment has already succeeded.",
                code="PAYMENT_ALREADY_SUCCEEDED",
            )

        if payment.status == payment_models.PaymentStatus.FAILED:
            if result == payment_schemas.PaymentResult.FAILURE:
                return payment
            raise app.core.exceptions.ConflictException(
                message="Payment has failed and cannot succeed.",
                code="PAYMENT_NOT_PENDING",
            )

        if result == payment_schemas.PaymentResult.FAILURE:
            payment.status = payment_models.PaymentStatus.FAILED
            await self.session.commit()
            return payment

        if order.status != order_models.OrderStatus.PENDING_PAYMENT:
            raise app.core.exceptions.ConflictException(
                message="Order is not payable.",
                code="ORDER_NOT_PAYABLE",
            )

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
                await self.inventory_service.confirm_sale(
                    item.variant_id,
                    item.quantity,
                    order_id=order.id,
                    commit=False,
                )
        except Exception:
            await self.session.rollback()
            raise

        from_status = order.status
        order.status = order_models.OrderStatus.PAID
        order.events.append(
            order_models.OrderEvent(
                from_status=from_status,
                to_status=order_models.OrderStatus.PAID,
                actor_user_id=user_id,
                reason="Payment succeeded",
            )
        )
        payment.status = payment_models.PaymentStatus.SUCCEEDED

        await self.session.commit()
        return payment

    @staticmethod
    def _generate_payment_no() -> str:
        return f"PAY-{uuid.uuid4().hex[:28]}"
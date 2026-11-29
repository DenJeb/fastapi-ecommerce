import sqlalchemy
import sqlalchemy.ext.asyncio

import app.modules.payments.models as payment_models


class PaymentRepository:
    def __init__(self, session: sqlalchemy.ext.asyncio.AsyncSession):
        self.session = session

    async def get_by_id(self, payment_id: int) -> payment_models.Payment | None:
        return await self.session.get(payment_models.Payment, payment_id)

    async def get_by_id_for_update(self, payment_id: int) -> payment_models.Payment | None:
        result = await self.session.execute(
            sqlalchemy.select(payment_models.Payment)
            .where(payment_models.Payment.id == payment_id)
            .with_for_update()
        )
        return result.scalar_one_or_none()

    async def get_pending_by_order_id(self, order_id: int) -> payment_models.Payment | None:
        result = await self.session.execute(
            sqlalchemy.select(payment_models.Payment)
            .where(
                payment_models.Payment.order_id == order_id,
                payment_models.Payment.status == payment_models.PaymentStatus.PENDING,
            )
            .order_by(payment_models.Payment.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    def add(self, payment: payment_models.Payment) -> None:
        self.session.add(payment)
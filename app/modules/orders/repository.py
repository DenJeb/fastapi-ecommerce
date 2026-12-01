import datetime

import sqlalchemy
import sqlalchemy.ext.asyncio
import sqlalchemy.orm

import app.modules.orders.models as order_models


class OrderRepository:
    def __init__(self, session: sqlalchemy.ext.asyncio.AsyncSession):
        self.session = session

    async def get_by_idempotency_key(self, user_id: int, key: str) -> order_models.Order | None:
        result = await self.session.execute(
            sqlalchemy.select(order_models.Order).where(
                order_models.Order.user_id == user_id,
                order_models.Order.idempotency_key == key,
            )
        )
        return result.scalar_one_or_none()

    async def get_by_id(self, order_id: int) -> order_models.Order | None:
        return await self.session.get(order_models.Order, order_id)

    async def list_by_user(
        self,
        user_id: int,
        page: int,
        page_size: int,
    ) -> tuple[list[order_models.Order], int]:
        count_stmt = (
            sqlalchemy.select(sqlalchemy.func.count())
            .select_from(order_models.Order)
            .where(order_models.Order.user_id == user_id)
        )
        stmt = (
            sqlalchemy.select(order_models.Order)
            .options(
                sqlalchemy.orm.lazyload(order_models.Order.items),
                sqlalchemy.orm.lazyload(order_models.Order.events),
            )
            .where(order_models.Order.user_id == user_id)
        )

        total = await self.session.scalar(count_stmt)
        result = await self.session.execute(
            stmt.order_by(
                order_models.Order.created_at.desc(),
                order_models.Order.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.scalars().all()), int(total or 0)

    async def list_all(
        self,
        page: int,
        page_size: int,
        status: order_models.OrderStatus | None = None,
    ) -> tuple[list[order_models.Order], int]:
        count_stmt = sqlalchemy.select(
            sqlalchemy.func.count()
        ).select_from(order_models.Order)
        stmt = sqlalchemy.select(order_models.Order).options(
            sqlalchemy.orm.lazyload(order_models.Order.items),
            sqlalchemy.orm.lazyload(order_models.Order.events),
        )

        if status is not None:
            condition = order_models.Order.status == status
            count_stmt = count_stmt.where(condition)
            stmt = stmt.where(condition)

        total = await self.session.scalar(count_stmt)
        result = await self.session.execute(
            stmt.order_by(
                order_models.Order.created_at.desc(),
                order_models.Order.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.scalars().all()), int(total or 0)

    async def list_expired_pending_order_ids(
        self,
        cutoff: datetime.datetime,
        limit: int,
    ) -> list[int]:
        result = await self.session.execute(
            sqlalchemy.select(order_models.Order.id)
            .where(
                order_models.Order.status == order_models.OrderStatus.PENDING_PAYMENT,
                order_models.Order.created_at < cutoff,
            )
            .order_by(order_models.Order.created_at)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_by_id_for_update(self, order_id: int) -> order_models.Order | None:
        result = await self.session.execute(
            sqlalchemy.select(order_models.Order)
            .where(order_models.Order.id == order_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    def add(self, order: order_models.Order) -> None:
        self.session.add(order)
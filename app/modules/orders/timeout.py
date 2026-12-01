import asyncio
import datetime
import logging

import app.core.config
import app.core.time
import app.db.session
import app.modules.orders.repository
import app.modules.orders.service

logger = logging.getLogger(__name__)

BATCH_SIZE = 100


async def cancel_expired_orders() -> int:
    cutoff = app.core.time.utc_now() - datetime.timedelta(
        minutes=app.core.config.settings.order_payment_timeout_minutes
    )

    async with app.db.session.async_session_factory() as session:
        repository = app.modules.orders.repository.OrderRepository(session)
        order_ids = await repository.list_expired_pending_order_ids(
            cutoff, BATCH_SIZE
        )

    cancelled = 0
    for order_id in order_ids:
        async with app.db.session.async_session_factory() as session:
            try:
                service = app.modules.orders.service.OrderService(session)
                if await service.cancel_expired_order(order_id, cutoff):
                    cancelled += 1
            except Exception:
                await session.rollback()
                logger.exception(
                    "Failed to cancel expired order: %s", order_id
                )

    if cancelled:
        logger.info("Cancelled %s expired orders", cancelled)
    return cancelled


async def run_timeout_sweeper() -> None:
    while True:
        try:
            await cancel_expired_orders()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Expired order sweep failed")

        await asyncio.sleep(
            app.core.config.settings.order_timeout_sweep_seconds
        )
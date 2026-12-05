import fastapi
import sqlalchemy.ext.asyncio

import app.db.dependencies
import app.modules.auth.dependencies
import app.modules.auth.models as auth_models
import app.modules.auth.service
import app.modules.payments.models as payment_models
import app.modules.payments.schemas as payment_schemas
import app.modules.payments.service

router = fastapi.APIRouter(tags=["支付"])


@router.post(
    "/orders/{order_id}/payments",
    response_model=payment_schemas.PaymentResponse,
    status_code=201,
    summary="创建模拟支付",
)
async def create_payment(
    order_id: int,
    response: fastapi.Response,
    current_user: auth_models.User = fastapi.Depends(
        app.modules.auth.dependencies.get_current_user
    ),
    db_session: sqlalchemy.ext.asyncio.AsyncSession = fastapi.Depends(
        app.db.dependencies.get_db_session
    ),
) -> payment_models.Payment:
    service = app.modules.payments.service.PaymentService(db_session)
    payment, created = await service.create_payment(
        current_user.id, order_id
    )
    if not created:
        response.status_code = 200
    return payment


@router.post(
    "/payments/{payment_id}/simulate-result",
    response_model=payment_schemas.PaymentResponse,
    summary="模拟支付结果",
)
async def simulate_payment_result(
    payment_id: int,
    payload: payment_schemas.SimulatePaymentRequest,
    current_user: auth_models.User = fastapi.Depends(
        app.modules.auth.dependencies.get_current_user
    ),
    db_session: sqlalchemy.ext.asyncio.AsyncSession = fastapi.Depends(
        app.db.dependencies.get_db_session
    ),
) -> payment_models.Payment:
    service = app.modules.payments.service.PaymentService(db_session)
    is_admin = app.modules.auth.service.has_role(
        current_user, app.modules.auth.service.ADMIN_ROLE_NAME
    )
    return await service.simulate_result(
        current_user.id,
        is_admin,
        payment_id,
        payload.result,
    )


@router.post(
    "/admin/payments/{payment_id}/refund",
    response_model=payment_schemas.PaymentResponse,
    tags=["管理端支付"],
    summary="管理员退款",
)
async def refund_payment(
    payment_id: int,
    current_user: auth_models.User = fastapi.Depends(
        app.modules.auth.dependencies.require_admin
    ),
    db_session: sqlalchemy.ext.asyncio.AsyncSession = fastapi.Depends(
        app.db.dependencies.get_db_session
    ),
) -> payment_models.Payment:
    service = app.modules.payments.service.PaymentService(db_session)
    return await service.refund_payment(
        payment_id, actor_user_id=current_user.id
    )
import fastapi
import sqlalchemy.ext.asyncio

import app.db.dependencies
import app.modules.auth.dependencies
import app.modules.auth.models as auth_models
import app.modules.orders.models as order_models
import app.modules.orders.schemas as order_schemas
import app.modules.orders.service

router = fastapi.APIRouter(tags=["订单"])


@router.get(
    "/orders",
    response_model=order_schemas.OrderListResponse,
    summary="获取我的订单列表",
)
async def list_my_orders(
    page: int = fastapi.Query(default=1, ge=1),
    page_size: int = fastapi.Query(default=20, ge=1, le=100),
    current_user: auth_models.User = fastapi.Depends(
        app.modules.auth.dependencies.get_current_user
    ),
    db_session: sqlalchemy.ext.asyncio.AsyncSession = fastapi.Depends(
        app.db.dependencies.get_db_session
    ),
) -> order_schemas.OrderListResponse:
    service = app.modules.orders.service.OrderService(db_session)
    orders, total = await service.list_user_orders(current_user.id, page, page_size)
    return order_schemas.OrderListResponse(
        items=[
            order_schemas.OrderListItemResponse.model_validate(order)
            for order in orders
        ],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get(
    "/orders/{order_id}",
    response_model=order_schemas.OrderDetailResponse,
    summary="获取我的订单详情",
)
async def get_my_order(
    order_id: int,
    current_user: auth_models.User = fastapi.Depends(
        app.modules.auth.dependencies.get_current_user
    ),
    db_session: sqlalchemy.ext.asyncio.AsyncSession = fastapi.Depends(
        app.db.dependencies.get_db_session
    ),
) -> order_models.Order:
    service = app.modules.orders.service.OrderService(db_session)
    return await service.get_user_order(current_user.id, order_id)


@router.post(
    "/orders/{order_id}/cancel",
    response_model=order_schemas.OrderDetailResponse,
    summary="取消订单",
)
async def cancel_my_order(
    order_id: int,
    current_user: auth_models.User = fastapi.Depends(
        app.modules.auth.dependencies.get_current_user
    ),
    db_session: sqlalchemy.ext.asyncio.AsyncSession = fastapi.Depends(
        app.db.dependencies.get_db_session
    ),
) -> order_models.Order:
    service = app.modules.orders.service.OrderService(db_session)
    return await service.cancel_order(current_user.id, order_id)


@router.get(
    "/admin/orders",
    response_model=order_schemas.OrderListResponse,
    tags=["管理端订单"],
    dependencies=[fastapi.Depends(app.modules.auth.dependencies.require_admin)],
    summary="获取全部订单",
)
async def list_all_orders(
    page: int = fastapi.Query(default=1, ge=1),
    page_size: int = fastapi.Query(default=20, ge=1, le=100),
    status: order_models.OrderStatus | None = fastapi.Query(default=None),
    db_session: sqlalchemy.ext.asyncio.AsyncSession = fastapi.Depends(
        app.db.dependencies.get_db_session
    ),
) -> order_schemas.OrderListResponse:
    service = app.modules.orders.service.OrderService(db_session)
    orders, total = await service.list_all_orders(page, page_size, status)
    return order_schemas.OrderListResponse(
        items=[
            order_schemas.OrderListItemResponse.model_validate(order)
            for order in orders
        ],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get(
    "/admin/orders/{order_id}",
    response_model=order_schemas.OrderDetailResponse,
    tags=["管理端订单"],
    dependencies=[fastapi.Depends(app.modules.auth.dependencies.require_admin)],
    summary="获取订单详情",
)
async def get_order_as_admin(
    order_id: int,
    db_session: sqlalchemy.ext.asyncio.AsyncSession = fastapi.Depends(
        app.db.dependencies.get_db_session
    ),
) -> order_models.Order:
    service = app.modules.orders.service.OrderService(db_session)
    return await service.get_admin_order(order_id)


@router.post(
    "/admin/orders/{order_id}/fulfill",
    response_model=order_schemas.OrderDetailResponse,
    tags=["管理端订单"],
    summary="订单发货",
)
async def fulfill_order(
    order_id: int,
    current_user: auth_models.User = fastapi.Depends(
        app.modules.auth.dependencies.require_admin
    ),
    db_session: sqlalchemy.ext.asyncio.AsyncSession = fastapi.Depends(
        app.db.dependencies.get_db_session
    ),
) -> order_models.Order:
    service = app.modules.orders.service.OrderService(db_session)
    return await service.fulfill_order(order_id, current_user.id)
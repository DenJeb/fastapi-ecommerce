import datetime
import decimal

import pydantic

import app.modules.orders.models as order_models


class OrderItemResponse(pydantic.BaseModel):
    id: int
    variant_id: int | None
    product_name: str
    sku: str
    variant_name: str
    unit_price: decimal.Decimal
    quantity: int
    line_total: decimal.Decimal

    model_config = pydantic.ConfigDict(from_attributes=True)

    @pydantic.field_serializer("unit_price", "line_total")
    def serialize_amount(self, value: decimal.Decimal) -> str:
        return format(value, "f")


class OrderResponse(pydantic.BaseModel):
    id: int
    order_no: str
    status: order_models.OrderStatus
    currency: str
    subtotal: decimal.Decimal
    discount_total: decimal.Decimal
    total_amount: decimal.Decimal
    created_at: datetime.datetime
    cancelled_at: datetime.datetime | None
    items: list[OrderItemResponse]

    model_config = pydantic.ConfigDict(from_attributes=True)

    @pydantic.field_serializer("subtotal", "discount_total", "total_amount")
    def serialize_amount(self, value: decimal.Decimal) -> str:
        return format(value, "f")


class OrderEventResponse(pydantic.BaseModel):
    id: int
    from_status: order_models.OrderStatus | None
    to_status: order_models.OrderStatus | None
    actor_user_id: int | None
    reason: str | None
    created_at: datetime.datetime

    model_config = pydantic.ConfigDict(from_attributes=True)


class OrderDetailResponse(OrderResponse):
    events: list[OrderEventResponse]


class OrderListItemResponse(pydantic.BaseModel):
    id: int
    order_no: str
    status: order_models.OrderStatus
    currency: str
    total_amount: decimal.Decimal
    created_at: datetime.datetime

    model_config = pydantic.ConfigDict(from_attributes=True)

    @pydantic.field_serializer("total_amount")
    def serialize_total(self, value: decimal.Decimal) -> str:
        return format(value, "f")


class OrderListResponse(pydantic.BaseModel):
    items: list[OrderListItemResponse]
    page: int
    page_size: int
    total: int
import datetime
import decimal
import enum

import pydantic

import app.modules.payments.models as payment_models


class PaymentResult(enum.StrEnum):
    SUCCESS = "SUCCESS"
    FAILURE = "FAILURE"


class PaymentResponse(pydantic.BaseModel):
    id: int
    order_id: int
    payment_no: str
    method: payment_models.PaymentMethod
    status: payment_models.PaymentStatus
    amount: decimal.Decimal
    created_at: datetime.datetime
    updated_at: datetime.datetime

    model_config = pydantic.ConfigDict(from_attributes=True)

    @pydantic.field_serializer("amount")
    def serialize_amount(self, value: decimal.Decimal) -> str:
        return format(value, "f")


class SimulatePaymentRequest(pydantic.BaseModel):
    result: PaymentResult
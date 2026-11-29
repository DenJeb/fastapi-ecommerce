import datetime
import decimal
import enum

import sqlalchemy
import sqlalchemy.orm

import app.core.time
import app.db.session
import app.modules.orders.models as order_models


class PaymentMethod(enum.StrEnum):
    MOCK = "MOCK"


class PaymentStatus(enum.StrEnum):
    PENDING = "PENDING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    REFUNDED = "REFUNDED"


class Payment(app.db.session.Base):
    __tablename__ = "payments"
    __table_args__ = (
        sqlalchemy.CheckConstraint(
            "amount >= 0",
            name="ck_payments_amount_non_negative",
        ),
    )

    id: sqlalchemy.orm.Mapped[int] = sqlalchemy.orm.mapped_column(
        sqlalchemy.BigInteger,
        primary_key=True,
        autoincrement=True,
    )
    order_id: sqlalchemy.orm.Mapped[int] = sqlalchemy.orm.mapped_column(
        sqlalchemy.ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    payment_no: sqlalchemy.orm.Mapped[str] = sqlalchemy.orm.mapped_column(
        sqlalchemy.String(32),
        unique=True,
        index=True,
        nullable=False,
    )
    method: sqlalchemy.orm.Mapped[PaymentMethod] = sqlalchemy.orm.mapped_column(
        sqlalchemy.Enum(
            PaymentMethod,
            name="payment_method",
            native_enum=False,
            length=20,
            create_constraint=True,
        ),
        nullable=False,
    )
    status: sqlalchemy.orm.Mapped[PaymentStatus] = sqlalchemy.orm.mapped_column(
        sqlalchemy.Enum(
            PaymentStatus,
            name="payment_status",
            native_enum=False,
            length=20,
            create_constraint=True,
        ),
        default=PaymentStatus.PENDING,
        nullable=False,
        index=True,
    )
    amount: sqlalchemy.orm.Mapped[decimal.Decimal] = sqlalchemy.orm.mapped_column(
        sqlalchemy.Numeric(12, 2),
        nullable=False,
    )
    idempotency_key: sqlalchemy.orm.Mapped[str | None] = sqlalchemy.orm.mapped_column(
        sqlalchemy.String(64),
        unique=True,
        nullable=True,
    )
    created_at: sqlalchemy.orm.Mapped[datetime.datetime] = sqlalchemy.orm.mapped_column(
        sqlalchemy.DateTime,
        default=app.core.time.utc_now,
        nullable=False,
    )
    updated_at: sqlalchemy.orm.Mapped[datetime.datetime] = sqlalchemy.orm.mapped_column(
        sqlalchemy.DateTime,
        default=app.core.time.utc_now,
        onupdate=app.core.time.utc_now,
        nullable=False,
    )

    order: sqlalchemy.orm.Mapped[order_models.Order] = sqlalchemy.orm.relationship(
        lazy="selectin",
    )
"""remove unused payment idempotency key

Revision ID: 24ef836c0299
Revises: b9e84853fe57
Create Date: 2026-11-30 20:38:26.662162

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '24ef836c0299'
down_revision: Union[str, Sequence[str], None] = 'b9e84853fe57'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 先删唯一索引，再删列
    op.drop_index("idempotency_key", table_name="payments")
    op.drop_column("payments", "idempotency_key")


def downgrade() -> None:
    op.add_column(
        "payments",
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "idempotency_key",
        "payments",
        ["idempotency_key"],
        unique=True,
    )

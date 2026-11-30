"""club cooldown reset

Момент, когда владелец платформы сбросил ожидание всем гостям клуба.

Revision ID: d7f3b92c5e14
Revises: c4e8a1f20b96
Create Date: 2026-12-01 00:30:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'd7f3b92c5e14'
down_revision: Union[str, Sequence[str], None] = 'c4e8a1f20b96'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("clubs", sa.Column("cooldown_reset_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("clubs", "cooldown_reset_at")

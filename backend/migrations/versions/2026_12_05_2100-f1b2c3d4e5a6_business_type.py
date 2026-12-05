"""business type

Тип заведения: компьютерный клуб, кофейня, барбершоп. Все существующие клубы — компьютерные.

Revision ID: f1b2c3d4e5a6
Revises: e9a4c7d81b35
Create Date: 2026-12-05 21:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'f1b2c3d4e5a6'
down_revision: Union[str, Sequence[str], None] = 'e9a4c7d81b35'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("clubs", sa.Column("business_type", sa.String(32), nullable=False, server_default="club"))
    op.create_check_constraint("business_type", "clubs", "business_type IN ('club', 'coffee', 'barber')")


def downgrade() -> None:
    op.drop_constraint("business_type", "clubs", type_="check")
    op.drop_column("clubs", "business_type")

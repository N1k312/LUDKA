"""guest club login

Логин гостя в системе заведения (ПК-клуб): вводится при регистрации, админ видит его при выдаче приза.

Revision ID: d4e8b2f1a7c3
Revises: c3d9a1e6f402
Create Date: 2026-12-11 12:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'd4e8b2f1a7c3'
down_revision: Union[str, Sequence[str], None] = 'c3d9a1e6f402'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("guests", sa.Column("club_login", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("guests", "club_login")

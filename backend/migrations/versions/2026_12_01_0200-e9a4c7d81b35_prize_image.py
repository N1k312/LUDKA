"""prize image

Картинка приза (имя файла в MEDIA_DIR/<club_id>/).

Revision ID: e9a4c7d81b35
Revises: d7f3b92c5e14
Create Date: 2026-12-01 02:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'e9a4c7d81b35'
down_revision: Union[str, Sequence[str], None] = 'd7f3b92c5e14'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("prize_options", sa.Column("image", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("prize_options", "image")

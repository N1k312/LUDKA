"""guest waits

Ожидание гостя, удалившего свои данные (/forget): HMAC вместо Telegram id и время, до которого ждать.

Revision ID: c3d9a1e6f402
Revises: a8c4e2f7b913
Create Date: 2026-12-10 23:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'c3d9a1e6f402'
down_revision: Union[str, Sequence[str], None] = 'a8c4e2f7b913'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "guest_waits",
        sa.Column("club_id", sa.BigInteger(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["club_id"], ["clubs.id"], name=op.f("fk_guest_waits_club_id_clubs"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("club_id", "key", name=op.f("pk_guest_waits")),
    )


def downgrade() -> None:
    op.drop_table("guest_waits")

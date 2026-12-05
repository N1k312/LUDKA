"""play credits

Попытки за визит (барбершоп): сотрудник отмечает визит, гость получает одну игру.

Revision ID: a8c4e2f7b913
Revises: f1b2c3d4e5a6
Create Date: 2026-12-05 23:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'a8c4e2f7b913'
down_revision: Union[str, Sequence[str], None] = 'f1b2c3d4e5a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "play_credits",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("club_id", sa.BigInteger(), nullable=False),
        sa.Column("guest_id", sa.BigInteger(), nullable=False),
        sa.Column("granted_by", sa.BigInteger(), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("play_id", sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(["club_id"], ["clubs.id"], name=op.f("fk_play_credits_club_id_clubs"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["club_id", "guest_id"], ["guests.club_id", "guests.id"],
                                name=op.f("fk_play_credits_club_id_guest_id_guests"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["club_id", "play_id"], ["plays.club_id", "plays.id"],
                                name=op.f("fk_play_credits_club_id_play_id_plays")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_play_credits")),
    )
    op.create_index("ix_play_credits_guest", "play_credits", ["club_id", "guest_id", "granted_at"])
    op.create_index("ix_play_credits_club_time", "play_credits", ["club_id", "granted_at"])


def downgrade() -> None:
    op.drop_index("ix_play_credits_club_time", table_name="play_credits")
    op.drop_index("ix_play_credits_guest", table_name="play_credits")
    op.drop_table("play_credits")

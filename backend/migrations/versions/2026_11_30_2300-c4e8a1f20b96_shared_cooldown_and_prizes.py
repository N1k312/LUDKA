"""shared cooldown and prizes

Лимит и призы — одни на все игры клуба.
Лимит клуба = самый долгий лимит среди включённых игр. Призы: остаётся список одной игры
(включённой, в которой есть приз с промокодом; при равенстве — колесо, стаканчики, кейс),
призы остальных игр выключаются (строки остаются: на них ссылаются игры и промокоды).

Revision ID: c4e8a1f20b96
Revises: b7c1d2e3f405
Create Date: 2026-11-30 23:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'c4e8a1f20b96'
down_revision: Union[str, Sequence[str], None] = 'b7c1d2e3f405'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

GAME_ORDER = "CASE {0}.game_type WHEN 'wheel' THEN 0 WHEN 'cups' THEN 1 ELSE 2 END"


def upgrade() -> None:
    op.add_column("clubs", sa.Column("cooldown_seconds", sa.Integer(), server_default="604800", nullable=False))
    op.execute(
        "UPDATE clubs SET cooldown_seconds = COALESCE("
        "(SELECT max(g.cooldown_seconds) FROM games_config g WHERE g.club_id = clubs.id AND g.enabled), 604800)"
    )
    op.execute("ALTER TABLE clubs ADD CONSTRAINT ck_clubs_cooldown_positive CHECK (cooldown_seconds > 0)")
    op.drop_column("games_config", "cooldown_seconds")

    op.execute(
        "UPDATE prize_options p SET active = false FROM ("
        " SELECT DISTINCT ON (o.club_id) o.club_id, o.game_type FROM prize_options o"
        " LEFT JOIN games_config g ON g.club_id = o.club_id AND g.game_type = o.game_type"
        " WHERE o.active AND NOT o.is_empty AND o.weight > 0"
        f" ORDER BY o.club_id, COALESCE(g.enabled, false) DESC, {GAME_ORDER.format('o')}"
        ") keep WHERE keep.club_id = p.club_id AND p.active AND p.game_type <> keep.game_type"
    )
    op.drop_column("prize_options", "game_type")

    op.drop_index("ix_plays_guest_game_time", table_name="plays")
    op.create_index("ix_plays_guest_time", "plays", ["club_id", "guest_id", "played_at"])


def downgrade() -> None:
    op.drop_index("ix_plays_guest_time", table_name="plays")
    op.create_index("ix_plays_guest_game_time", "plays", ["club_id", "guest_id", "game_type", "played_at"])

    # Все призы возвращаются колесу: к какой игре приз относился раньше, уже неизвестно.
    op.add_column("prize_options", sa.Column("game_type", sa.String(16), server_default="wheel", nullable=False))
    op.alter_column("prize_options", "game_type", server_default=None)
    op.execute("ALTER TABLE prize_options ADD CONSTRAINT ck_prize_options_game_type "
               "CHECK (game_type IN ('wheel', 'cups', 'case'))")

    op.add_column("games_config", sa.Column("cooldown_seconds", sa.Integer(), server_default="604800", nullable=False))
    op.alter_column("games_config", "cooldown_seconds", server_default=None)
    op.execute("UPDATE games_config g SET cooldown_seconds = c.cooldown_seconds FROM clubs c WHERE c.id = g.club_id")
    op.execute("ALTER TABLE games_config ADD CONSTRAINT ck_games_config_cooldown_positive CHECK (cooldown_seconds > 0)")
    # Без своих призов стаканчики и кейс в старой версии работать не могут.
    op.execute("UPDATE games_config SET enabled = (game_type = 'wheel')")
    op.drop_column("clubs", "cooldown_seconds")

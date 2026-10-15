"""Collect junglers, to find out whether jungle data is worth using.

Revision ID: 0030
Revises: 0029

One row per team per corpus game: that team's jungler, the enemy jungler, the
result and a few basic stats (jungle camps taken, kills/deaths/assists, gold,
damage, vision, summoner spells). It is filled from the same match summary the
crawler already fetches, so it costs no extra Riot requests, and no player id is
stored. Rows go away with their match (ON DELETE CASCADE). Games already
crawled are not backfilled.
"""

from alembic import op


revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE jungle_game (
            match_id            TEXT      NOT NULL
                                          REFERENCES match(match_id) ON DELETE CASCADE,
            team_id             SMALLINT  NOT NULL,
            platform            TEXT      NOT NULL,
            patch               TEXT      NOT NULL,
            band                tier_band NOT NULL,
            champion_id         INT       NOT NULL,
            enemy_champion_id   INT       NOT NULL,
            win                 BOOLEAN   NOT NULL,
            kills               SMALLINT  NOT NULL,
            deaths              SMALLINT  NOT NULL,
            assists             SMALLINT  NOT NULL,
            gold_earned         INT       NOT NULL,
            jungle_cs           INT       NOT NULL,
            dmg_to_champs       INT       NOT NULL,
            vision_score        SMALLINT  NOT NULL,
            summoner1_id        SMALLINT,
            summoner2_id        SMALLINT,
            game_duration_s     INT       NOT NULL,
            PRIMARY KEY (match_id, team_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX idx_jungle_matchup ON jungle_game "
        "(platform, patch, band, champion_id, enemy_champion_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS jungle_game")

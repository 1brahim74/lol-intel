"""Collect bot-lane duos.

Revision ID: 0029
Revises: 0028

One row per team per corpus game: that team's ADC and support, the enemy ADC and
support, and whether the team won. It is filled from the same match summary the
crawler already fetches, so it costs no extra Riot requests. No player id is
stored. Rows go away with their match (ON DELETE CASCADE). Games that already
passed through the crawler are not backfilled; the table fills from now on.
"""

from alembic import op


revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE bot_lane_game (
            match_id          TEXT      NOT NULL
                                        REFERENCES match(match_id) ON DELETE CASCADE,
            team_id           SMALLINT  NOT NULL,
            platform          TEXT      NOT NULL,
            patch             TEXT      NOT NULL,
            band              tier_band NOT NULL,
            adc_id            INT       NOT NULL,
            support_id        INT       NOT NULL,
            enemy_adc_id      INT       NOT NULL,
            enemy_support_id  INT       NOT NULL,
            win               BOOLEAN   NOT NULL,
            PRIMARY KEY (match_id, team_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX idx_bot_lane_duo ON bot_lane_game "
        "(platform, patch, band, adc_id, support_id)"
    )
    op.execute(
        "CREATE INDEX idx_bot_lane_enemy ON bot_lane_game "
        "(platform, patch, band, enemy_adc_id, enemy_support_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS bot_lane_game")

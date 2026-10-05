"""Record the levels at which lane opponents killed each other.

Revision ID: 0022
Revises: 0021

Three parallel arrays on the killer's lane_matchup row: their level, the
victim's level, and whether the kill was solo. They feed the per-level "who
wins the 1v1" chart on matchup guides. NULL means the timeline was never
processed for this row; an empty array means it was, with no lane kills.

Nullable columns without a default are a catalog-only change, so this does not
rewrite lane_matchup, and the rows retire with their match like every other
lane fact.

The chart reads one champion pair across every band, platform, and patch in
the counter window. idx_matchup_lookup leads with platform, patch, and band,
so that read would walk the whole index. The partial pair index covers only
rows with recorded lane kills: empty at creation, it grows with new timelines
instead of duplicating the existing four million rows.
"""

from alembic import op


revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE lane_matchup ADD COLUMN lane_kill_levels SMALLINT[]")
    op.execute("ALTER TABLE lane_matchup ADD COLUMN lane_kill_opp_levels SMALLINT[]")
    op.execute("ALTER TABLE lane_matchup ADD COLUMN lane_kill_solo BOOLEAN[]")
    op.execute(
        "CREATE INDEX ix_lane_matchup_kill_pair "
        "ON lane_matchup (role, champion_id, opponent_id) "
        "WHERE lane_kill_levels IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_lane_matchup_kill_pair")
    op.execute("ALTER TABLE lane_matchup DROP COLUMN lane_kill_solo")
    op.execute("ALTER TABLE lane_matchup DROP COLUMN lane_kill_opp_levels")
    op.execute("ALTER TABLE lane_matchup DROP COLUMN lane_kill_levels")

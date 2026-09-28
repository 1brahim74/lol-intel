"""A champion's served win rate per band, without requiring all three bands.

`agg_champion_served` (migration 0005) already computes the right basis for a
champion's win rate in one band -- the region-pooled rate when EUW and KR agree
(section 5.3), the EUW-only rate and a region-sensitive flag when they do not or
were never compared. It just will not say so for a band on its own: its
`bands_on_basis = 3` gate exists for the Executability Gap, which genuinely
needs LOW, MID and HIGH together and drops a champion that has only two of them
rather than show a gap with a hole in it.

A tier list asks a different question -- one band, every champion who cleared
it -- and the all-three gate is the wrong answer to that question for the same
reason `serve.py`'s `_selected_pair_stat` exists: "a viewer asking the Low
question should not lose an earned Low result just because High is still
filling." This view is that same basis-selection logic, band by band, with the
all-three requirement removed. It reads nothing `agg_champion_served` does not
already read, so nothing here can disagree with it about which basis a champion
is served from.

Deliberately a plain view, not materialised: `agg_champion_pooled` and
`agg_champion_band` (0005) are its only real cost, and `agg_champion_band` is
already refreshed every five minutes by `counters/refresh.py`, so a view on top
of it is always as current as that refresh -- no second schedule to keep in
step with the first.
"""

from __future__ import annotations

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE VIEW agg_champion_served_band AS
        SELECT
            p.patch, p.role, p.champion_id, 'MAJOR'::text AS source,
            p.band, p.n, p.wins, p.winrate, p.ci95, v.poolable
        FROM agg_champion_pooled p
        JOIN agg_region_agreement v
          ON v.patch = p.patch
         AND v.role = p.role
         AND v.champion_id = p.champion_id
        WHERE v.poolable IS TRUE

        UNION ALL

        SELECT
            b.patch, b.role, b.champion_id, 'EUW'::text AS source,
            b.band, b.n, b.wins, b.winrate, b.ci95, v.poolable
        FROM agg_champion_band b
        LEFT JOIN agg_region_agreement v
          ON v.patch = b.patch
         AND v.role = b.role
         AND v.champion_id = b.champion_id
        WHERE b.platform = 'euw1'
          AND v.poolable IS NOT TRUE
        """
    )


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS agg_champion_served_band")

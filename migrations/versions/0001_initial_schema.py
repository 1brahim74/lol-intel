"""Initial schema (plan section 8, 9.1).

Everything the crawl depends on ships in this one migration -- including several
columns and structures nothing reads until Phase 5 or 6. That is deliberate:
adding them later is either a full re-crawl (the three trap columns) or an
awkward migration against a live table (the enum, the partial unique index).

Revision ID: 0001
Revises:
"""

from __future__ import annotations

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ------------------------------------------------------------------ enum --
    # Declaration order is load bearing: Postgres enums sort in declaration
    # order, so LOW < MID < HIGH makes the monotonicity check (5.1.1) a plain
    # ORDER BY rather than a CASE repeated in every query.
    #
    # Getting this right now matters because ALTER TYPE ... ADD VALUE against a
    # populated table is awkward and historically cannot run inside a
    # transaction block -- i.e. inside an Alembic migration.
    #
    #   LOW  = Gold, Platinum
    #   MID  = Emerald, Diamond
    #   HIGH = Master, Grandmaster, Challenger
    op.execute("CREATE TYPE tier_band AS ENUM ('LOW', 'MID', 'HIGH')")

    # ---------------------------------------------------------------- player --
    # puuid is globally unique across regions, so it stands alone as the PK;
    # platform is stored because the seeders are per-platform and because it
    # lets this table double as a puuid -> known-rank index later.
    op.execute(
        """
        CREATE TABLE player (
            puuid         TEXT PRIMARY KEY,
            platform      TEXT      NOT NULL,
            band          tier_band NOT NULL,
            tier          TEXT,
            division      TEXT,
            league_points INT,
            seen_at       TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX idx_player_platform_band ON player (platform, band)")

    # ----------------------------------------------------------------- match --
    op.execute(
        """
        CREATE TABLE match (
            match_id        TEXT PRIMARY KEY,
            platform        TEXT        NOT NULL,
            queue_id        INT         NOT NULL,
            patch           TEXT        NOT NULL,
            band            tier_band   NOT NULL,
            game_start      TIMESTAMPTZ NOT NULL,
            game_duration_s INT         NOT NULL,
            has_timeline    BOOLEAN     NOT NULL DEFAULT FALSE,
            -- TRUE only for rows the crawler writes from a corpus platform.
            -- On-demand viewer lookups (any region, unreliable band attribution)
            -- leave the FALSE default and are excluded from every aggregate.
            -- Defaults FALSE so a new write path cannot opt in by accident.
            is_corpus       BOOLEAN     NOT NULL DEFAULT FALSE,
            ingested_at     TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX idx_match_patch_band ON match (platform, patch, band) "
        "WHERE is_corpus"
    )
    op.execute("CREATE INDEX idx_match_ingested ON match (ingested_at)")

    # ---------------------------------------------------------- lane_matchup --
    # One row per TOP/MID laner, four per match. Denormalised deliberately: the
    # alternative is a self-join on every request. -> ADR-002.
    op.execute(
        """
        CREATE TABLE lane_matchup (
            match_id       TEXT      NOT NULL
                                     REFERENCES match(match_id) ON DELETE CASCADE,
            participant_id SMALLINT  NOT NULL,
            puuid          TEXT      NOT NULL,
            role           TEXT      NOT NULL,       -- 'TOP' | 'MIDDLE'
            band           tier_band NOT NULL,
            patch          TEXT      NOT NULL,
            -- Denormalised from match (ADR-002). Every aggregate groups by it,
            -- so adding a corpus region later is a config entry plus a new
            -- crawl: no migration, no backfill.
            platform       TEXT      NOT NULL,
            champion_id    INT       NOT NULL,
            opponent_id    INT       NOT NULL,
            win            BOOLEAN   NOT NULL,
            gold_earned    INT       NOT NULL,
            cs             INT       NOT NULL,
            kills          SMALLINT  NOT NULL,
            deaths         SMALLINT  NOT NULL,
            assists        SMALLINT  NOT NULL,
            dmg_to_champs  INT       NOT NULL,
            vision_score   SMALLINT  NOT NULL,
            -- Free in the match summary; forgetting any of these means a full
            -- re-crawl. Stored from day one even though nothing reads them
            -- until Phase 5/7.
            primary_style  SMALLINT,
            sub_style      SMALLINT,
            keystone_id    INT,
            perk_ids       INT[],
            summoner1_id   SMALLINT,
            summoner2_id   SMALLINT,
            final_items    INT[],
            -- NULL until the Corpus B worker fills it from the timeline (6.0).
            -- Corpus A rows stay NULL, and that is expected, not a gap.
            laning_end_s   SMALLINT,
            PRIMARY KEY (match_id, participant_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX idx_matchup_lookup ON lane_matchup "
        "(platform, patch, band, role, champion_id, opponent_id)"
    )
    op.execute(
        "CREATE INDEX idx_matchup_otp ON lane_matchup "
        "(platform, patch, band, champion_id, puuid)"
    )
    op.execute("CREATE INDEX idx_matchup_puuid ON lane_matchup (puuid)")

    # -------------------------------------------------- timeline (corpus B) --
    op.execute(
        """
        CREATE TABLE timeline_frame (
            match_id       TEXT     NOT NULL,
            participant_id SMALLINT NOT NULL,
            minute         SMALLINT NOT NULL,
            total_gold     INT      NOT NULL,
            current_gold   INT      NOT NULL,   -- D1
            xp             INT      NOT NULL,
            minions_killed SMALLINT NOT NULL,
            level          SMALLINT NOT NULL,
            pos_x          INT,                 -- D3, D5
            pos_y          INT,
            PRIMARY KEY (match_id, participant_id, minute)
        )
        """
    )

    # ITEM_PURCHASED only; ITEM_UNDO resolved at parse time.
    op.execute(
        """
        CREATE TABLE item_event (
            match_id       TEXT     NOT NULL,
            participant_id SMALLINT NOT NULL,
            ts_ms          INT      NOT NULL,
            item_id        INT      NOT NULL,
            PRIMARY KEY (match_id, participant_id, ts_ms, item_id)
        )
        """
    )

    # CHAMPION_KILL, LEVEL_UP, TURRET_PLATE_DESTROYED, WARD_PLACED,
    # BUILDING_KILL (carries laneType + towerType -> laning_end_s, 6.0).
    op.execute(
        """
        CREATE TABLE lane_event (
            match_id   TEXT     NOT NULL,
            ts_ms      INT      NOT NULL,
            event_type TEXT     NOT NULL,
            actor_id   SMALLINT,
            victim_id  SMALLINT,
            pos_x      INT,
            pos_y      INT,
            payload    JSONB
        )
        """
    )
    op.execute("CREATE INDEX idx_lane_event ON lane_event (match_id, event_type)")

    # ----------------------------------------------------------- crawl_queue --
    # Match IDs carry a platform prefix (EUW1_..., KR_...) so they are globally
    # unique; platform is stored anyway to avoid parsing the id.
    #
    # status: PENDING | DONE | FAILED | SKIPPED_ROLES | SKIPPED_SHORT
    #   SKIPPED_ROLES  -- Riot's inferred roles did not yield exactly one TOP
    #                     and one MIDDLE per team. A normal operating condition,
    #                     not a bug; watch the rate rather than the count.
    #   SKIPPED_SHORT  -- remake or early surrender; would poison every p50.
    #   SKIPPED_QUEUE  -- not the corpus queue. Discovery filters server-side,
    #                     so this is defence in depth against a misconfigured
    #                     QUEUE_ID or a future write path (Phase 3 viewers).
    op.execute(
        """
        CREATE TABLE crawl_queue (
            match_id   TEXT PRIMARY KEY,
            platform   TEXT      NOT NULL,
            band       tier_band NOT NULL,
            corpus     CHAR(1)   NOT NULL DEFAULT 'A',
            status     TEXT      NOT NULL DEFAULT 'PENDING',
            attempts   SMALLINT  NOT NULL DEFAULT 0,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX idx_queue_pending ON crawl_queue (status, corpus, platform) "
        "WHERE status = 'PENDING'"
    )

    # ------------------------------------------------------------------- job --
    op.execute(
        """
        CREATE TABLE job (
            job_id     UUID PRIMARY KEY,
            puuid      TEXT NOT NULL,
            status     TEXT NOT NULL DEFAULT 'QUEUED',
            total      INT  NOT NULL DEFAULT 0,
            completed  INT  NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )

    # ----------------------------------------------------------- patch_state --
    # Section 9.1 rollover. Ships now rather than at Phase 5 because adding a
    # partial unique index to a live table later is more disruptive than
    # creating it empty today.
    op.execute(
        """
        CREATE TABLE patch_state (
            patch       TEXT PRIMARY KEY,
            status      TEXT NOT NULL DEFAULT 'INCOMING',  -- INCOMING|ACTIVE|RETIRED
            released_at TIMESTAMPTZ,
            promoted_at TIMESTAMPTZ,
            retired_at  TIMESTAMPTZ
        )
        """
    )
    # At most one ACTIVE patch, enforced by the database rather than by
    # discipline. Serving two patches at once is the failure this prevents.
    op.execute(
        "CREATE UNIQUE INDEX one_active_patch ON patch_state ((status)) "
        "WHERE status = 'ACTIVE'"
    )


def downgrade() -> None:
    for table in (
        "patch_state",
        "job",
        "crawl_queue",
        "lane_event",
        "item_event",
        "timeline_frame",
        "lane_matchup",
        "match",
        "player",
    ):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    op.execute("DROP TYPE IF EXISTS tier_band")

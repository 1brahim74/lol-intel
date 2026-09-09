-- S1-C acceptance. Run BEFORE a single row is written.
--
-- Every check here guards something that is cheap now and expensive later:
-- the three trap columns mean a full re-crawl if missed, the enum order carries
-- the monotonicity check and cannot be altered in a transaction once populated,
-- and is_corpus is what keeps viewer matches out of the baselines.
--
--   docker compose exec -T postgres psql -U lolintel -d lolintel -f - < scripts/verify_schema.sql

\echo '== 1. The three re-crawl traps: all must be present =='
SELECT 'tier_band type' AS check,
       EXISTS (SELECT 1 FROM pg_type WHERE typname = 'tier_band') AS ok
UNION ALL
SELECT 'lane_matchup.perk_ids',
       EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'lane_matchup' AND column_name = 'perk_ids')
UNION ALL
SELECT 'lane_matchup.final_items',
       EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'lane_matchup' AND column_name = 'final_items');

\echo ''
\echo '== 2. Band enum, IN ORDER. Must be exactly: LOW, MID, HIGH =='
-- Order is load bearing: enums sort in declaration order, so LOW < MID < HIGH
-- makes the monotonicity check an ORDER BY instead of a CASE in every query.
SELECT e.enumsortorder AS ord, e.enumlabel AS band
FROM pg_enum e
JOIN pg_type t ON t.oid = e.enumtypid
WHERE t.typname = 'tier_band'
ORDER BY e.enumsortorder;

\echo ''
\echo '== 3. is_corpus exists and defaults FALSE =='
-- Defaulting FALSE is what stops a future write path opting into the baselines
-- by accident (R13). Expect: column_default = false, is_nullable = NO.
SELECT column_name, column_default, is_nullable
FROM information_schema.columns
WHERE table_name = 'match' AND column_name = 'is_corpus';

\echo ''
\echo '== 4. platform is a column on lane_matchup (keeps extra regions additive) =='
SELECT column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_name = 'lane_matchup' AND column_name = 'platform';

\echo ''
\echo '== 5. laning_end_s exists and is NULLABLE (Corpus A leaves it empty) =='
SELECT column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_name = 'lane_matchup' AND column_name = 'laning_end_s';

\echo ''
\echo '== 6. Exactly one ACTIVE patch is enforced by the DB, not by discipline =='
SELECT indexname, indexdef
FROM pg_indexes
WHERE tablename = 'patch_state' AND indexname = 'one_active_patch';

\echo ''
\echo '== 7. All nine tables present =='
SELECT tablename
FROM pg_tables
WHERE schemaname = 'public' AND tablename <> 'alembic_version'
ORDER BY tablename;

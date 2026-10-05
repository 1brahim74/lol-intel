from __future__ import annotations

from lol_intel.db.retention import RETENTION_RULES, expired_condition
from scripts.prune_personal_data import LOCK_ID, prune


class FakeCursor:
    def __init__(self, *, lock_acquired: bool = True, rowcounts=(3, 2, 1)):
        self.lock_acquired = lock_acquired
        self.rowcounts = list(rowcounts)
        self.statements: list[tuple[str, tuple | None]] = []
        self.rowcount = -1

    def execute(self, sql: str, params: tuple | None = None) -> None:
        self.statements.append((sql, params))
        if sql.startswith("DELETE"):
            self.rowcount = self.rowcounts.pop(0)

    def fetchone(self):
        return (self.lock_acquired,)


def test_prune_takes_transaction_scoped_lock_and_deletes_every_rule():
    cursor = FakeCursor()

    deleted = prune(cursor)

    assert cursor.statements[0] == (
        "SELECT pg_try_advisory_xact_lock(%s)",
        (LOCK_ID,),
    )
    deletes = [sql for sql, _ in cursor.statements[1:]]
    assert deletes == [
        f"DELETE FROM {rule.table} WHERE {expired_condition(rule)}"
        for rule in RETENTION_RULES
    ]
    assert deleted == {"viewer_matches": 3, "jobs": 2, "performance_samples": 1}
    # The xact lock is released by commit/rollback; an explicit unlock would
    # fail inside an aborted transaction and hide the real error.
    assert not any("unlock" in sql for sql, _ in cursor.statements)


def test_prune_skips_when_another_run_holds_the_lock():
    cursor = FakeCursor(lock_acquired=False)

    assert prune(cursor) is None
    assert len(cursor.statements) == 1


def test_job_rule_only_expires_finished_jobs():
    jobs = next(rule for rule in RETENTION_RULES if rule.name == "jobs")

    assert expired_condition(jobs) == (
        "created_at < now() - INTERVAL '90 days' "
        "AND status IN ('DONE', 'FAILED')"
    )


def test_grace_days_extend_the_window():
    viewer = next(rule for rule in RETENTION_RULES if rule.name == "viewer_matches")

    assert expired_condition(viewer, grace_days=2) == (
        "fetched_at < now() - INTERVAL '367 days'"
    )

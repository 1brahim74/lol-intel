"""Static safety checks for the production backup shell script."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "scripts/backup_database.sh").read_text(encoding="utf-8")


def test_fetch_mode_reserves_required_wal():
    assert "--wal-method=fetch" in SCRIPT
    assert "BACKUP_WAL_KEEP_MB:-8192" in SCRIPT
    assert "ALTER SYSTEM SET wal_keep_size" in SCRIPT
    assert "SELECT pg_reload_conf()" in SCRIPT
    assert "wal_keep_size = '${backup_wal_keep_mb}MB'; SELECT" not in SCRIPT


def test_wal_setting_is_restored_by_the_exit_cleanup():
    cleanup = SCRIPT.split("cleanup_backup_session()", 1)[1].split(
        "trap cleanup_backup_session EXIT", 1
    )[0]
    assert "original_wal_keep_mb" in cleanup
    assert "ALTER SYSTEM SET wal_keep_size" in cleanup


def test_incomplete_backup_is_never_published_directly():
    assert 'staging_key="staging/' in SCRIPT
    assert 'key="daily/' in SCRIPT
    assert SCRIPT.index('staging_key="staging/') < SCRIPT.index(
        's3 cp "s3://${BACKUP_BUCKET}/${staging_key}"'
    )
    # The upload-only IAM principal intentionally cannot read object tags.
    # Avoid the high-level CLI's extra GetObjectTagging call during publish.
    assert "--copy-props none" in SCRIPT


def test_large_retention_copies_use_multipart_capable_tag_free_copy():
    """CopyObject is limited to 5 GB; physical backups are tens of GB."""
    retention = SCRIPT.split("day_of_week=$(date -u +%u)", 1)[1]
    assert "s3api copy-object" not in retention
    assert retention.count("s3 cp") == 2
    assert retention.count("--copy-props none") == 2
    assert "weekly/laninglab-${stamp}.base.tar.zst" in retention
    assert "monthly/laninglab-${stamp}.base.tar.zst" in retention

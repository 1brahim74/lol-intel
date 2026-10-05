#!/usr/bin/env bash
set -Eeuo pipefail

APP_DIR=${APP_DIR:-/opt/lol-intel}
BACKUP_ENV=${BACKUP_ENV:-$APP_DIR/.backup.env}
AWS_CLI_IMAGE=${AWS_CLI_IMAGE:-amazon/aws-cli:2.29.0}
staging_key=""
original_wal_keep_mb=""
wal_keep_changed=0

set_backup_dump_signal() {
    signal=$1
    (
        cd "$APP_DIR"
        docker compose exec -T postgres sh -lc "pkill -${signal} pg_basebackup" \
            >/dev/null 2>&1 || true
    )
}

# A physical backup and a materialized-view refresh both consume disk I/O.
# Give the user-facing refresh strict priority: pause pg_basebackup while a
# REFRESH statement is active, then continue the same consistent snapshot.
# The uploader simply waits on its pipe; its multipart upload stays valid.
monitor_refresh_priority() {
    uploader_pid=$1
    paused=0
    while kill -0 "$uploader_pid" 2>/dev/null; do
        if ! refresh_active=$(docker compose exec -T postgres psql \
            -U "${POSTGRES_USER:-lolintel}" \
            -d "${POSTGRES_DB:-lolintel}" -Atc \
            "SELECT EXISTS (SELECT 1 FROM pg_stat_activity WHERE state = 'active' AND query LIKE 'REFRESH MATERIALIZED VIEW%')" \
            2>/dev/null); then
            # A database restart is also a reason not to keep producing dump
            # bytes. Cleanup will handle a genuinely failed session.
            refresh_active=t
        fi
        if [ "$refresh_active" = "t" ] && [ "$paused" -eq 0 ]; then
            set_backup_dump_signal STOP
            paused=1
            echo "backup paused: aggregate refresh has priority"
        elif [ "$refresh_active" != "t" ] && [ "$paused" -eq 1 ]; then
            set_backup_dump_signal CONT
            paused=0
            echo "backup resumed: aggregate refresh finished"
        fi
        sleep 5
    done
    if [ "$paused" -eq 1 ]; then
        set_backup_dump_signal CONT
    fi
}

exec 9>/var/lock/laninglab-db-backup.lock
if ! flock -n 9; then
    echo "backup skipped: another backup is running"
    exit 0
fi

if [ ! -r "$BACKUP_ENV" ]; then
    echo "backup failed: $BACKUP_ENV is missing or unreadable" >&2
    exit 1
fi

set -a
# shellcheck disable=SC1090
. "$BACKUP_ENV"
set +a
: "${BACKUP_BUCKET:?BACKUP_BUCKET is required}"
: "${AWS_DEFAULT_REGION:?AWS_DEFAULT_REGION is required}"

# `docker compose exec` can be interrupted while PostgreSQL's backup session
# keeps running. Give that session a unique application name and reap it on
# every exit path so a cancelled backup cannot keep reading production files
# after its uploader and lock are gone.
cleanup_backup_session() {
    # A priority monitor may have stopped the client. Resume it before
    # terminating the server-side session so no stopped child can survive.
    set_backup_dump_signal CONT
    (
        cd "$APP_DIR"
        docker compose exec -T postgres psql \
            -U "${POSTGRES_USER:-lolintel}" \
            -d "${POSTGRES_DB:-lolintel}" -Atc \
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = 'laninglab_backup' AND pid <> pg_backend_pid()" \
            >/dev/null 2>&1 || true
    )

    # -X fetch collects the required WAL after copying the data files. Keep a
    # bounded safety window while the backup runs, then put PostgreSQL back on
    # its exact previous setting even after cancellation or upload failure.
    if [ "$wal_keep_changed" -eq 1 ] && [ -n "$original_wal_keep_mb" ]; then
        (
            cd "$APP_DIR"
            docker compose exec -T postgres psql \
                -U "${POSTGRES_USER:-lolintel}" \
                -d "${POSTGRES_DB:-lolintel}" -v ON_ERROR_STOP=1 -At \
                -c "ALTER SYSTEM SET wal_keep_size = '${original_wal_keep_mb}MB'" \
                -c "SELECT pg_reload_conf()" \
                >/dev/null 2>&1 || true
        )
    fi

    # A stream can be interrupted after S3 has accepted bytes but before
    # pg_dump has produced a complete archive. Never expose that object under
    # daily/, where the restore verifier deliberately chooses the newest key.
    # Clean both a completed staging object and any in-flight multipart upload.
    if [ -n "${staging_key:-}" ]; then
        upload_ids=$(docker run --rm --env-file "$BACKUP_ENV" "$AWS_CLI_IMAGE" \
            s3api list-multipart-uploads --bucket "$BACKUP_BUCKET" \
            --prefix "$staging_key" \
            --query "Uploads[?Key=='$staging_key'].UploadId" --output text \
            2>/dev/null || true)
        for upload_id in $upload_ids; do
            [ "$upload_id" != "None" ] || continue
            docker run --rm --env-file "$BACKUP_ENV" "$AWS_CLI_IMAGE" \
                s3api abort-multipart-upload --bucket "$BACKUP_BUCKET" \
                --key "$staging_key" --upload-id "$upload_id" \
                >/dev/null 2>&1 || true
        done
        docker run --rm --env-file "$BACKUP_ENV" "$AWS_CLI_IMAGE" \
            s3api delete-object --bucket "$BACKUP_BUCKET" --key "$staging_key" \
            >/dev/null 2>&1 || true
    fi
}
trap cleanup_backup_session EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

cd "$APP_DIR"
backup_wal_keep_mb=${BACKUP_WAL_KEEP_MB:-8192}
case "$backup_wal_keep_mb" in
    ''|*[!0-9]*)
        echo "backup failed: BACKUP_WAL_KEEP_MB must be an integer" >&2
        exit 1
        ;;
esac
original_wal_keep_mb=$(docker compose exec -T postgres psql \
    -U "${POSTGRES_USER:-lolintel}" -d "${POSTGRES_DB:-lolintel}" -Atc \
    "SELECT setting FROM pg_settings WHERE name = 'wal_keep_size'")
case "$original_wal_keep_mb" in
    ''|*[!0-9]*)
        echo "backup failed: could not read the current wal_keep_size" >&2
        exit 1
        ;;
esac
if [ "$original_wal_keep_mb" -lt "$backup_wal_keep_mb" ]; then
    docker compose exec -T postgres psql \
        -U "${POSTGRES_USER:-lolintel}" -d "${POSTGRES_DB:-lolintel}" \
        -v ON_ERROR_STOP=1 -At \
        -c "ALTER SYSTEM SET wal_keep_size = '${backup_wal_keep_mb}MB'" \
        -c "SELECT pg_reload_conf()" \
        >/dev/null
    wal_keep_changed=1
fi

stamp=$(date -u +%Y-%m-%dT%H-%M-%SZ)
key="daily/laninglab-${stamp}.base.tar.zst"
staging_key="staging/laninglab-${stamp}.base.tar.zst"
db_size=$(docker compose exec -T postgres psql \
    -U "${POSTGRES_USER:-lolintel}" -d "${POSTGRES_DB:-lolintel}" -Atc \
    "SELECT pg_database_size(current_database())")

echo "backup started: s3://${BACKUP_BUCKET}/${key} (database_bytes=${db_size})"
set +e
docker compose exec -T -e PGAPPNAME=laninglab_backup postgres pg_basebackup \
    -U "${POSTGRES_USER:-lolintel}" \
    -D - --format=tar --wal-method=fetch --checkpoint=fast \
    --compress=client-zstd:1 --no-sync \
| docker run --rm -i --env-file "$BACKUP_ENV" "$AWS_CLI_IMAGE" \
    s3 cp - "s3://${BACKUP_BUCKET}/${staging_key}" \
    --only-show-errors --expected-size "$db_size" &
uploader_pid=$!
monitor_refresh_priority "$uploader_pid" &
monitor_pid=$!
wait "$uploader_pid"
pipeline_status=$?
kill "$monitor_pid" >/dev/null 2>&1 || true
wait "$monitor_pid" >/dev/null 2>&1 || true
set_backup_dump_signal CONT
set -e
if [ "$pipeline_status" -ne 0 ]; then
    exit "$pipeline_status"
fi

docker run --rm --env-file "$BACKUP_ENV" "$AWS_CLI_IMAGE" \
    s3api head-object --bucket "$BACKUP_BUCKET" --key "$staging_key" \
    --query '{bytes:ContentLength,encrypted:ServerSideEncryption}' --output json

# Publishing is a server-side copy. Only a dump whose complete producer and
# uploader pipeline exited successfully can ever acquire a daily/ key.
docker run --rm --env-file "$BACKUP_ENV" "$AWS_CLI_IMAGE" \
    s3 cp "s3://${BACKUP_BUCKET}/${staging_key}" \
    "s3://${BACKUP_BUCKET}/${key}" --sse AES256 --copy-props none \
    --only-show-errors

docker run --rm --env-file "$BACKUP_ENV" "$AWS_CLI_IMAGE" \
    s3api head-object --bucket "$BACKUP_BUCKET" --key "$key" \
    --query '{bytes:ContentLength,encrypted:ServerSideEncryption}' --output json

day_of_week=$(date -u +%u)
day_of_month=$(date -u +%d)
if [ "$day_of_week" = "7" ]; then
    docker run --rm --env-file "$BACKUP_ENV" "$AWS_CLI_IMAGE" \
        s3api copy-object --bucket "$BACKUP_BUCKET" \
        --copy-source "${BACKUP_BUCKET}/${key}" \
        --key "weekly/laninglab-${stamp}.base.tar.zst" \
        --server-side-encryption AES256 >/dev/null
fi
if [ "$day_of_month" = "01" ]; then
    docker run --rm --env-file "$BACKUP_ENV" "$AWS_CLI_IMAGE" \
        s3api copy-object --bucket "$BACKUP_BUCKET" \
        --copy-source "${BACKUP_BUCKET}/${key}" \
        --key "monthly/laninglab-${stamp}.base.tar.zst" \
        --server-side-encryption AES256 >/dev/null
fi

echo "backup completed: s3://${BACKUP_BUCKET}/${key}"

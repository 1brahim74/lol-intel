#!/bin/sh
set -eu

revision=${1:?revision is required}
case "$revision" in
    *[!0-9a-f]*) echo "revision must be hexadecimal" >&2; exit 2 ;;
esac

wait_healthy() {
    service=$1
    attempts=0
    while [ "$attempts" -lt 72 ]; do
        container_id=$(docker compose ps -q "$service")
        if [ -n "$container_id" ]; then
            status=$(docker inspect --format \
                '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' \
                "$container_id")
            case "$status" in
                healthy|running) return 0 ;;
                unhealthy|exited|dead)
                    echo "$service failed its deployment health gate: $status" >&2
                    docker compose logs --tail=100 "$service" >&2 || true
                    return 1
                    ;;
            esac
        fi
        attempts=$((attempts + 1))
        sleep 5
    done
    echo "$service did not become healthy within 360 seconds" >&2
    docker compose logs --tail=100 "$service" >&2 || true
    return 1
}

# Unpacking a release only adds and overwrites files, so a file deleted in Git
# would otherwise stay on disk and keep being built (the removed refunds page
# was still served this way). Delete exactly the files release $1 tracked and
# release $2 does not. Untracked server files such as .env and releases/ are in
# neither archive, so they can never be listed here.
prune_release_files() {
    from_tar="releases/$1.tar"
    to_tar="releases/$2.tar"
    [ -f "$from_tar" ] && [ -f "$to_tar" ] || return 0
    tar -tf "$from_tar" | grep -v '/$' | sort >/tmp/lol-intel-from-files
    tar -tf "$to_tar" | grep -v '/$' | sort >/tmp/lol-intel-to-files
    comm -23 /tmp/lol-intel-from-files /tmp/lol-intel-to-files | while IFS= read -r path; do
        echo "removing file deleted in $2: $path"
        rm -f -- "$path"
    done
    rm -f /tmp/lol-intel-from-files /tmp/lol-intel-to-files
}

cd /opt/lol-intel
mkdir -p releases
cp "/tmp/lol-intel-${revision}.tar" "releases/${revision}.tar"
rm "/tmp/lol-intel-${revision}.tar"

previous=""
if [ -f .deploy-current ]; then
    previous=$(cat .deploy-current)
fi
if [ -n "$previous" ] && [ "$previous" != "$revision" ]; then
    prune_release_files "$previous" "$revision"
fi

docker compose build api crawler viewer_worker refresh privacy_maintenance migrate web
for service in api crawler viewer_worker refresh privacy_maintenance migrate web; do
    image="lol-intel-${service}"
    docker image inspect "${image}:latest" >/dev/null 2>&1 || continue
    docker tag "${image}:latest" "${image}:${revision}"
done

docker compose run --rm migrate
docker compose up -d api viewer_worker crawler web
# Caddy resolves Compose service names at startup. Recreate it after either
# upstream is replaced so it cannot retain a dead container address.
docker compose up -d --force-recreate proxy
for service in postgres redis api crawler viewer_worker web proxy; do
    wait_healthy "$service"
done
install -m 0644 deploy/lol-intel-refresh.cron /etc/cron.d/lol-intel-refresh
chmod 0700 scripts/backup_database.sh
install -m 0644 deploy/lol-intel-backup.cron /etc/cron.d/lol-intel-backup
install -m 0644 deploy/lol-intel-privacy.cron /etc/cron.d/lol-intel-privacy
systemctl restart cron

if [ -n "$previous" ] && [ "$previous" != "$revision" ]; then
    printf '%s\n' "$previous" >.deploy-previous
fi
printf '%s\n' "$revision" >.deploy-current
docker compose ps

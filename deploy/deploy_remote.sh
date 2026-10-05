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

cd /opt/lol-intel
mkdir -p releases
cp "/tmp/lol-intel-${revision}.tar" "releases/${revision}.tar"
rm "/tmp/lol-intel-${revision}.tar"

previous=""
if [ -f .deploy-current ]; then
    previous=$(cat .deploy-current)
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

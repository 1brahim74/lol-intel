#!/bin/sh
set -eu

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
                    echo "$service failed its rollback health gate: $status" >&2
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
revision=${1:-}
if [ -z "$revision" ] && [ -f .deploy-previous ]; then
    revision=$(cat .deploy-previous)
fi
case "$revision" in
    ""|*[!0-9a-f]*) echo "no valid rollback revision is available" >&2; exit 2 ;;
esac
test -f "releases/${revision}.tar"

current=$(cat .deploy-current 2>/dev/null || true)
tar -xf "releases/${revision}.tar" -C /opt/lol-intel
sed -i 's/\r$//' deploy/*.sh deploy/*.cron scripts/*.sh
chmod 0700 scripts/backup_database.sh
install -m 0644 deploy/lol-intel-refresh.cron /etc/cron.d/lol-intel-refresh
install -m 0644 deploy/lol-intel-backup.cron /etc/cron.d/lol-intel-backup
install -m 0644 deploy/lol-intel-privacy.cron /etc/cron.d/lol-intel-privacy
for service in api crawler viewer_worker refresh privacy_maintenance migrate web; do
    image="lol-intel-${service}"
    docker image inspect "${image}:${revision}" >/dev/null 2>&1 || continue
    docker tag "${image}:${revision}" "${image}:latest"
done
docker compose up -d --force-recreate api viewer_worker crawler web proxy
for service in postgres redis api crawler viewer_worker web proxy; do
    wait_healthy "$service"
done
systemctl restart cron
if [ -n "$current" ]; then
    printf '%s\n' "$current" >.deploy-previous
fi
printf '%s\n' "$revision" >.deploy-current
docker compose ps

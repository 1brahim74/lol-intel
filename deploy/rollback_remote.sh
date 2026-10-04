#!/bin/sh
set -eu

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
for service in api crawler viewer_worker refresh migrate web; do
    image="lol-intel-${service}"
    docker image inspect "${image}:${revision}" >/dev/null 2>&1 || continue
    docker tag "${image}:${revision}" "${image}:latest"
done
docker compose up -d --force-recreate api viewer_worker crawler web proxy
systemctl restart cron
if [ -n "$current" ]; then
    printf '%s\n' "$current" >.deploy-previous
fi
printf '%s\n' "$revision" >.deploy-current
docker compose ps

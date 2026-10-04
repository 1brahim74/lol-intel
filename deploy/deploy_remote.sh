#!/bin/sh
set -eu

revision=${1:?revision is required}
case "$revision" in
    *[!0-9a-f]*) echo "revision must be hexadecimal" >&2; exit 2 ;;
esac

cd /opt/lol-intel
mkdir -p releases
cp "/tmp/lol-intel-${revision}.tar" "releases/${revision}.tar"
tar -xf "/tmp/lol-intel-${revision}.tar" -C /opt/lol-intel
rm "/tmp/lol-intel-${revision}.tar"

previous=""
if [ -f .deploy-current ]; then
    previous=$(cat .deploy-current)
fi

docker compose build api crawler viewer_worker refresh migrate web
for service in api crawler viewer_worker refresh migrate web; do
    image="lol-intel-${service}"
    docker image inspect "${image}:latest" >/dev/null 2>&1 || continue
    docker tag "${image}:latest" "${image}:${revision}"
done

docker compose run --rm migrate
docker compose up -d api viewer_worker crawler web
# Caddy resolves Compose service names at startup. Recreate it after either
# upstream is replaced so it cannot retain a dead container address.
docker compose up -d --force-recreate proxy
install -m 0644 deploy/lol-intel-refresh.cron /etc/cron.d/lol-intel-refresh
install -m 0700 scripts/backup_database.sh /opt/lol-intel/scripts/backup_database.sh
install -m 0644 deploy/lol-intel-backup.cron /etc/cron.d/lol-intel-backup
systemctl restart cron

if [ -n "$previous" ] && [ "$previous" != "$revision" ]; then
    printf '%s\n' "$previous" >.deploy-previous
fi
printf '%s\n' "$revision" >.deploy-current
docker compose ps

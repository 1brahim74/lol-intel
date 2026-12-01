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

# Which services this host runs (docs/WORKER_SPLIT.md). A host without the
# file is the original single-host layout and runs everything.
role=all
if [ -f .host-role ]; then
    role=$(tr -d ' \r\n' <.host-role)
fi
case "$role" in
    all)
        build="api crawler viewer_worker refresh privacy_maintenance migrate web"
        start="api viewer_worker crawler web"
        check="postgres redis api crawler viewer_worker web proxy"
        ;;
    site)
        build="api viewer_worker privacy_maintenance migrate web"
        start="api viewer_worker web"
        check="postgres redis api viewer_worker web proxy"
        ;;
    worker)
        build="crawler refresh migrate"
        start="crawler"
        check="postgres crawler"
        ;;
    *) echo "unknown host role: $role" >&2; exit 2 ;;
esac
echo "host role: $role"

docker compose build $build
for service in $build; do
    image="lol-intel-${service}"
    docker image inspect "${image}:latest" >/dev/null 2>&1 || continue
    docker tag "${image}:latest" "${image}:${revision}"
done

docker compose run --rm migrate
if [ "$role" = worker ]; then
    # The crawler talks to the site's Redis; never start a local one for it.
    docker compose up -d --no-deps $start
else
    docker compose up -d $start
    # Caddy resolves Compose service names at startup. Recreate it after either
    # upstream is replaced so it cannot retain a dead container address.
    docker compose up -d --force-recreate proxy
fi
if [ "$role" = site ]; then
    # The crawler belongs to the worker now; make sure no copy runs here.
    docker compose stop crawler >/dev/null 2>&1 || true
fi
for service in $check; do
    wait_healthy "$service"
done

chmod 0700 scripts/backup_database.sh
if [ "$role" = site ]; then
    # Counters refresh runs on the worker, next to the corpus.
    rm -f /etc/cron.d/lol-intel-refresh
else
    install -m 0644 deploy/lol-intel-refresh.cron /etc/cron.d/lol-intel-refresh
fi
if [ "$role" = worker ]; then
    rm -f /etc/cron.d/lol-intel-privacy
else
    install -m 0644 deploy/lol-intel-privacy.cron /etc/cron.d/lol-intel-privacy
fi
if [ "$role" = worker ]; then
    # The S3 backup credentials live on the site host for now; the corpus
    # backup moves here in the clean-up step of docs/WORKER_SPLIT.md.
    rm -f /etc/cron.d/lol-intel-backup
else
    install -m 0644 deploy/lol-intel-backup.cron /etc/cron.d/lol-intel-backup
fi
if [ "$role" = site ]; then
    # Watched from the other host, so an outage of this one is still noticed.
    rm -f /etc/cron.d/lol-intel-uptime
else
    install -m 0644 deploy/lol-intel-uptime.cron /etc/cron.d/lol-intel-uptime
fi
systemctl restart cron

if [ -n "$previous" ] && [ "$previous" != "$revision" ]; then
    printf '%s\n' "$previous" >.deploy-previous
fi
printf '%s\n' "$revision" >.deploy-current
docker compose ps

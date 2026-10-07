#!/bin/bash
# One-time: give Postgres a new random password and Redis its first password.
# Run on the server as root:  bash /tmp/rotate_secrets.sh
# Takes a backup first, keeps a copy of the old .env, and prints no secrets.
set -euo pipefail
cd /opt/lol-intel

stamp=$(date -u +%Y%m%dT%H%M%SZ)
echo "1/6 backup"
/opt/lol-intel/scripts/backup_database.sh < /dev/null

echo "2/6 keep a copy of the current .env"
cp -p .env ".env.pre-rotation-$stamp"
chmod 600 ".env.pre-rotation-$stamp"

restore() {
    echo "FAILED: putting the old .env back"
    cp -p ".env.pre-rotation-$stamp" .env
}
trap restore ERR

new_pg=$(openssl rand -hex 24)
new_redis=$(openssl rand -hex 24)

setkey() { # setkey KEY VALUE  (values here are hex or fixed text: safe for sed)
    if grep -q "^$1=" .env; then
        sed -i "s|^$1=.*|$1=$2|" .env
    else
        printf '%s=%s\n' "$1" "$2" >> .env
    fi
}

echo "3/6 write new values to .env"
user=$(grep -E '^POSTGRES_USER=' .env | cut -d= -f2- || true); user=${user:-lolintel}
db=$(grep -E '^POSTGRES_DB=' .env | cut -d= -f2- || true); db=${db:-lolintel}
setkey POSTGRES_PASSWORD "$new_pg"
sed -i "s|^\(DATABASE_URL=[^:]*://[^:]*:\)[^@]*@|\1${new_pg}@|" .env
setkey REDIS_PASSWORD "$new_redis"
setkey REDIS_URL "redis://:${new_redis}@redis:6379/0"
grep -q "^DATABASE_URL=.*:${new_pg}@" .env

echo "4/6 change the database password"
docker compose exec -T postgres psql -U "$user" -d "$db" -c "ALTER USER \"$user\" PASSWORD '$new_pg'" < /dev/null

trap - ERR
echo "5/6 restart the services that use them (a few seconds of API errors)"
docker compose up -d --no-deps --force-recreate redis api crawler viewer_worker < /dev/null

echo "6/6 checks"
for i in $(seq 1 30); do
    healthy=$(docker compose ps --format '{{.Name}} {{.Health}}' < /dev/null | grep -c healthy || true)
    [ "$healthy" -ge 7 ] && break
    sleep 3
done
docker compose ps --format '{{.Name}} {{.Status}}' < /dev/null
echo -n "redis without password: "; docker compose exec -T -e REDISCLI_AUTH= redis redis-cli ping < /dev/null 2>&1 | head -1
echo -n "redis with password: "; docker compose exec -T redis redis-cli ping < /dev/null
echo -n "old database password rejected: "
docker compose exec -T -e PGPASSWORD=lolintel postgres psql -h 127.0.0.1 -U "$user" -d "$db" -Atc 'select 1' < /dev/null 2>&1 | head -1 || true
docker compose --profile operations run --rm --no-deps refresh < /dev/null | tail -3
curl -s -o /dev/null -w "site health: %{http_code}\n" http://127.0.0.1:8000/api/healthz || true
echo "done. old .env kept as /opt/lol-intel/.env.pre-rotation-$stamp"

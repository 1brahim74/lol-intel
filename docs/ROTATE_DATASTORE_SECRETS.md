# Rotating the database password and giving Redis a password

Production still runs Postgres with the default password, reachable only from containers on the compose network and from 127.0.0.1 on the host. Do this when you are ready for a brief restart (about 10 seconds of API errors). Take a backup first (`scripts/backup_database.sh`).

1. Pick a password: `openssl rand -hex 24`.
2. In `/opt/lol-intel/.env` set `POSTGRES_PASSWORD=<new>` and the same password inside `DATABASE_URL`.
3. Change it in the running database (the container's data volume keeps the old password until you do):
   `docker compose exec postgres psql -U lolintel -d lolintel -c "ALTER USER lolintel PASSWORD '<new>'"`
4. Recreate everything that reads the URL: `docker compose up -d --force-recreate api crawler viewer_worker` (the cron jobs `refresh`, `privacy_maintenance` and `migrate` read `.env` each time they start).
5. Check: `docker compose ps` shows everything healthy, the site loads, and `docker compose run --rm --no-deps refresh` finishes.

Redis (rate-limit counters and caches) has no password. To add one: set `--requirepass <value>` in the `redis` command in `docker-compose.yml`, change `REDIS_URL` to `redis://:<value>@redis:6379/0` in `.env`, and change the healthcheck to `redis-cli -a <value> ping`; then recreate `redis api crawler viewer_worker`. Do it together with the Postgres rotation so it is a single restart.

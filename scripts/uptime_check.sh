#!/bin/sh
# Uptime alert, run from the worker host every 5 minutes (deploy/lol-intel-uptime.cron).
#
# Checks the public home page and the API health endpoint from outside the site
# host. Posts to Discord only when the state changes: "down" after two failed
# checks in a row (one slow response is not an outage) and "back up" once a
# check passes again. Does nothing until ALERT_WEBHOOK_URL (or, failing that,
# FEEDBACK_WEBHOOK_URL) is set in /opt/lol-intel/.env.
set -u

ENV_FILE=${UPTIME_ENV_FILE:-/opt/lol-intel/.env}
STATE_DIR=${UPTIME_STATE_DIR:-/var/lib/lol-intel-uptime}
SITE=${UPTIME_SITE:-https://laning.gg}

setting() {
    grep -E "^$1=" "$ENV_FILE" 2>/dev/null | tail -n 1 | cut -d= -f2-
}

webhook=$(setting ALERT_WEBHOOK_URL)
[ -n "$webhook" ] || webhook=$(setting FEEDBACK_WEBHOOK_URL)
[ -n "$webhook" ] || exit 0
case "$webhook" in
    https://discord.com/api/webhooks/*|https://discordapp.com/api/webhooks/*) ;;
    *) echo "uptime: webhook is not a Discord webhook URL; not posting" >&2; exit 0 ;;
esac

mkdir -p "$STATE_DIR"
failures=$(cat "$STATE_DIR/failures" 2>/dev/null || echo 0)
state=$(cat "$STATE_DIR/state" 2>/dev/null || echo up)

problem=""
for path in / /api/healthz; do
    # curl already prints 000 when it gets no answer at all.
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$SITE$path")
    [ -n "$code" ] || code=000
    if [ "$code" != 200 ]; then
        problem="$path answered $code"
        break
    fi
done

post() {
    if [ -n "${UPTIME_DRY_RUN:-}" ]; then echo "POST: $1"; return; fi
    curl -s -o /dev/null --max-time 10 -H 'Content-Type: application/json' \
        -d "{\"content\": \"$1\"}" "$webhook" || true
}

if [ -n "$problem" ]; then
    failures=$((failures + 1))
    if [ "$failures" -ge 2 ] && [ "$state" = up ]; then
        post ":red_circle: laning.gg looks down: $problem (two checks in a row, $(date -u +%H:%M) UTC)."
        state=down
    fi
else
    if [ "$state" = down ]; then
        post ":green_circle: laning.gg is back up ($(date -u +%H:%M) UTC)."
    fi
    failures=0
    state=up
fi
echo "$failures" > "$STATE_DIR/failures"
echo "$state" > "$STATE_DIR/state"

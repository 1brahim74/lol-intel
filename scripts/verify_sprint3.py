"""Verify the live Sprint 3 API against its public contract.

This is an operator-facing, post-deploy check: it exercises lookup, job
progress, history, the case-insensitive cache path, and the documented error
responses.  It deliberately does not measure ingest rate or corpus purity;
those are SQL/runbook checks because this script has no database access.
"""

import argparse
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Any


# urlopen has no timeout of its own: a hung connection would stall this script
# forever, and an operator watching a silent terminal cannot tell that apart from
# a slow lookup. _safe_request turns the resulting error into a failed check.
REQUEST_TIMEOUT_SECONDS = 30

LOOKUP_STATUSES = {"QUEUED", "RUNNING", "DONE"}
JOB_STATUSES = {"QUEUED", "RUNNING", "DONE", "FAILED"}
HISTORY_KEYS = {
    "puuid",
    "route",
    "generated_at",
    "game_count",
    "no_ranked_games",
    "tilt_curve",
    "by_champion",
    "by_role",
    "by_hour",
}
JOB_KEYS = {"job_id", "puuid", "status", "total", "completed", "error"}
LOOKUP_KEYS = {"job_id", "puuid", "status"}
ERROR_KEYS = {"error", "message"}


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    passed: bool
    detail: str


def _check(name: str, passed: bool, detail: str) -> Check:
    return Check(name=name, passed=passed, detail=detail)


def _keys_check(name: str, body: object, expected: set[str]) -> Check:
    actual = set(body) if isinstance(body, dict) else None
    return _check(
        name,
        actual == expected,
        "body keys are exactly the contract keys"
        if actual == expected
        else f"expected keys {sorted(expected)}, got {sorted(actual) if actual is not None else 'non-object body'}",
    )


def check_lookup_response(status: int, body: object) -> list[Check]:
    """Return contract checks for a lookup response without doing I/O."""
    checks = [
        _check(
            "lookup.http_status",
            status == 202,
            "HTTP status is 202 Accepted" if status == 202 else f"expected HTTP 202, got {status}",
        ),
        _keys_check("lookup.keys", body, LOOKUP_KEYS),
    ]
    if isinstance(body, dict):
        lookup_status = body.get("status")
        checks.append(
            _check(
                "lookup.status",
                lookup_status in LOOKUP_STATUSES,
                "lookup status is a contract value"
                if lookup_status in LOOKUP_STATUSES
                else "lookup status must be QUEUED, RUNNING, or DONE",
            )
        )
    else:
        checks.append(_check("lookup.status", False, "body is not a JSON object"))
    return checks


def check_job_response(status: int, body: object) -> list[Check]:
    """Return contract checks for a job response without doing I/O."""
    checks = [
        _check(
            "job.http_status",
            status == 200,
            "HTTP status is 200 OK" if status == 200 else f"expected HTTP 200, got {status}",
        ),
        _keys_check("job.keys", body, JOB_KEYS),
    ]
    if not isinstance(body, dict):
        return checks + [
            _check("job.status", False, "body is not a JSON object"),
            _check("job.progress", False, "body is not a JSON object"),
            _check("job.error", False, "body is not a JSON object"),
        ]

    job_status = body.get("status")
    checks.append(
        _check(
            "job.status",
            job_status in JOB_STATUSES,
            "job status is a contract value"
            if job_status in JOB_STATUSES
            else "job status must be QUEUED, RUNNING, DONE, or FAILED",
        )
    )

    total = body.get("total")
    completed = body.get("completed")
    numbers = (
        isinstance(total, int)
        and not isinstance(total, bool)
        and total >= 0
        and isinstance(completed, int)
        and not isinstance(completed, bool)
        and completed >= 0
    )
    progress_ok = numbers and completed <= total
    checks.append(
        _check(
            "job.progress",
            progress_ok,
            "completed does not exceed total"
            if progress_ok
            else "total and completed must be non-negative integers with completed <= total",
        )
    )

    error = body.get("error")
    error_ok = error is not None if job_status == "FAILED" else error is None
    checks.append(
        _check(
            "job.error",
            error_ok,
            "error is present only for FAILED jobs"
            if error_ok
            else "error must be non-null only when status is FAILED",
        )
    )
    return checks


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)


def _bucket_checks(bucket: object, label: str) -> list[Check]:
    if not isinstance(bucket, dict):
        return [_check(f"history.{label}", False, "bucket is not a JSON object")]

    games = bucket.get("games")
    wins = bucket.get("wins")
    rate = bucket.get("win_rate")
    games_ok = isinstance(games, int) and not isinstance(games, bool) and games >= 1
    checks = [
        _check(
            f"history.{label}.games",
            games_ok,
            "games is at least 1" if games_ok else "games must be an integer at least 1",
        )
    ]
    if not games_ok:
        checks.append(_check(f"history.{label}.win_rate", False, "cannot calculate rate with invalid games"))
        return checks

    rate_ok = _is_number(rate) and 0 <= rate <= 1 and _is_number(wins)
    if rate_ok:
        expected = float(
            (Decimal(str(wins)) / Decimal(games)).quantize(
                Decimal("0.001"), rounding=ROUND_HALF_UP
            )
        )
        rate_ok = rate == expected
        rate_detail = (
            "win_rate is between 0 and 1 and equals wins/games rounded to 3 decimals"
            if rate_ok
            else f"win_rate must equal wins/games rounded to 3 decimals ({expected})"
        )
    else:
        rate_detail = "wins and win_rate must be numeric, with win_rate between 0 and 1"
    checks.append(_check(f"history.{label}.win_rate", rate_ok, rate_detail))
    return checks


def check_history_response(status: int, body: object, puuid: str) -> list[Check]:
    """Return all requested history-shape and bucket checks without I/O."""
    checks = [
        _check(
            "history.http_status",
            status == 200,
            "HTTP status is 200 OK" if status == 200 else f"expected HTTP 200, got {status}",
        ),
        _keys_check("history.keys", body, HISTORY_KEYS),
    ]
    if not isinstance(body, dict):
        return checks + [_check("history.body", False, "body is not a JSON object")]

    checks.append(
        _check(
            "history.puuid",
            body.get("puuid") == puuid,
            "history puuid matches the lookup" if body.get("puuid") == puuid else "history puuid does not match the lookup",
        )
    )
    generated_at = body.get("generated_at")
    generated_ok = isinstance(generated_at, str) and generated_at.endswith("Z")
    checks.append(
        _check(
            "history.generated_at",
            generated_ok,
            "generated_at is a UTC timestamp ending in Z"
            if generated_ok
            else "generated_at must be a string ending in Z",
        )
    )

    game_count = body.get("game_count")
    count_ok = isinstance(game_count, int) and not isinstance(game_count, bool) and game_count >= 0
    checks.append(
        _check(
            "history.game_count",
            count_ok,
            "game_count is a non-negative integer" if count_ok else "game_count must be a non-negative integer",
        )
    )
    no_ranked = body.get("no_ranked_games")
    lists = [body.get(name) for name in ("tilt_curve", "by_champion", "by_role", "by_hour")]
    lists_are_empty = all(isinstance(value, list) and not value for value in lists)
    expected_no_ranked = count_ok and game_count == 0 and lists_are_empty
    no_ranked_ok = isinstance(no_ranked, bool) and no_ranked == expected_no_ranked
    checks.append(
        _check(
            "history.no_ranked_games",
            no_ranked_ok,
            "no_ranked_games agrees with game_count and empty lists"
            if no_ranked_ok
            else "no_ranked_games must be true exactly for zero games with empty lists",
        )
    )

    route = body.get("route")
    route_ok = (isinstance(route, str) and bool(route.strip())) or (no_ranked is True and route is None)
    checks.append(
        _check(
            "history.route",
            route_ok,
            "route is non-empty, or null for no ranked games"
            if route_ok
            else "route must be a non-empty string (or null when no_ranked_games is true)",
        )
    )

    for list_name, values in zip(("tilt_curve", "by_champion", "by_role", "by_hour"), lists):
        if not isinstance(values, list):
            checks.append(_check(f"history.{list_name}.list", False, "value must be a JSON list"))
            continue
        for index, bucket in enumerate(values):
            checks.extend(_bucket_checks(bucket, f"{list_name}[{index}]"))

    tilt = body.get("tilt_curve")
    if isinstance(tilt, list):
        indexes = [item.get("game_index") for item in tilt if isinstance(item, dict)]
        tilt_ok = len(indexes) == len(tilt) and indexes == sorted(indexes)
        checks.append(
            _check(
                "history.tilt_curve.order",
                tilt_ok,
                "tilt_curve is sorted by game_index"
                if tilt_ok
                else "tilt_curve must be sorted by game_index",
            )
        )
    else:
        checks.append(_check("history.tilt_curve.order", False, "tilt_curve must be a JSON list"))

    by_hour = body.get("by_hour")
    if isinstance(by_hour, list):
        hours = [item.get("hour") for item in by_hour if isinstance(item, dict)]
        hours_ok = len(hours) == len(by_hour) and all(isinstance(hour, int) and not isinstance(hour, bool) and 0 <= hour <= 23 for hour in hours)
        checks.append(
            _check(
                "history.by_hour.values",
                hours_ok,
                "all by_hour hours are in 0..23"
                if hours_ok
                else "by_hour hours must be integers in 0..23",
            )
        )
    else:
        checks.append(_check("history.by_hour.values", False, "by_hour must be a JSON list"))
    return checks


def check_error_response(
    status: int, body: object, expected_status: int, expected_code: str
) -> list[Check]:
    """Return checks for the common, exact error response shape."""
    checks = [
        _check(
            "error.http_status",
            status == expected_status,
            f"HTTP status is {expected_status}"
            if status == expected_status
            else f"expected HTTP {expected_status}, got {status}",
        ),
        _keys_check("error.keys", body, ERROR_KEYS),
    ]
    if not isinstance(body, dict):
        return checks + [
            _check("error.code", False, "body is not a JSON object"),
            _check("error.message", False, "body is not a JSON object"),
        ]
    code_ok = body.get("error") == expected_code
    message = body.get("message")
    message_ok = isinstance(message, str) and bool(message.strip())
    checks.append(
        _check("error.code", code_ok, "error code matches the contract" if code_ok else "error code does not match the contract")
    )
    checks.append(
        _check("error.message", message_ok, "message is non-empty text" if message_ok else "message must be a non-empty string")
    )
    return checks


def _parse_body(raw: bytes) -> object:
    text = raw.decode("utf-8", errors="replace")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def request(base_url: str, method: str, path: str, payload: object = None) -> tuple[int, object]:
    """Make one JSON request, returning parsed JSON or raw text on bad JSON."""
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        base_url.rstrip("/") + path, data=data, headers=headers, method=method
    )
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return response.status, _parse_body(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, _parse_body(exc.read())


def _prefixed(checks: list[Check], prefix: str) -> list[Check]:
    return [Check(f"{prefix}.{check.name}", check.passed, check.detail) for check in checks]


def _different_case(riot_id: str) -> str:
    changed = riot_id.swapcase()
    if changed != riot_id:
        return changed
    changed = riot_id.upper()
    return changed if changed != riot_id else riot_id.lower()


def _safe_request(base_url: str, method: str, path: str, payload: object = None) -> tuple[int, object, str | None]:
    try:
        status, body = request(base_url, method, path, payload)
        return status, body, None
    except Exception as exc:  # network/DNS failures should become operator-visible checks
        return 0, None, f"request failed ({type(exc).__name__})"


def run_all(
    base_url: str, riot_id: str, timeout_seconds: float, poll_seconds: float
) -> list[Check]:
    """Run the Sprint 3 exit-gate HTTP checks in runbook order."""
    checks: list[Check] = []
    lookup_status, lookup_body, lookup_error = _safe_request(
        base_url, "POST", "/api/v1/lookups", {"riot_id": riot_id}
    )
    if lookup_error:
        checks.append(_check("lookup.request", False, lookup_error))
    else:
        checks.extend(check_lookup_response(lookup_status, lookup_body))

    job_id = lookup_body.get("job_id") if isinstance(lookup_body, dict) else None
    puuid = lookup_body.get("puuid") if isinstance(lookup_body, dict) else None
    identifiers_ok = isinstance(job_id, str) and bool(job_id) and isinstance(puuid, str) and bool(puuid)
    checks.append(
        _check(
            "lookup.identifiers",
            identifiers_ok,
            "lookup returned job_id and puuid" if identifiers_ok else "lookup did not return usable identifiers",
        )
    )

    final_job_status = 0
    final_job_body: object = None
    observed_progress: list[int] = []
    timed_out = False
    if identifiers_ok:
        deadline = time.monotonic() + max(0.0, timeout_seconds)
        while True:
            final_job_status, final_job_body, poll_error = _safe_request(
                base_url, "GET", f"/api/v1/jobs/{job_id}"
            )
            if isinstance(final_job_body, dict) and isinstance(final_job_body.get("completed"), int):
                observed_progress.append(final_job_body["completed"])
            if poll_error:
                checks.append(_check("job.poll_request", False, poll_error))
                break
            job_state = final_job_body.get("status") if isinstance(final_job_body, dict) else None
            if job_state in {"DONE", "FAILED"}:
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            time.sleep(min(poll_seconds, remaining))

        checks.extend(check_job_response(final_job_status, final_job_body))
        final_state = final_job_body.get("status") if isinstance(final_job_body, dict) else None
        reached_done = final_state == "DONE" and not timed_out
        if final_state == "FAILED":
            error_code = final_job_body.get("error") if isinstance(final_job_body, dict) else None
            done_detail = f"job ended FAILED ({error_code or 'unknown error'})"
        elif timed_out:
            done_detail = "job did not reach DONE before the timeout"
        else:
            done_detail = "job reached DONE" if reached_done else "job did not reach DONE"
        checks.append(_check("job.reached_done", reached_done, done_detail))
        advanced = any(later > earlier for earlier, later in zip(observed_progress, observed_progress[1:]))
        checks.append(
            _check(
                "job.progress_advanced",
                advanced,
                f"observed completed values: {observed_progress}"
                if advanced
                else f"completed did not advance; observed values: {observed_progress}",
            )
        )
    else:
        checks.extend(
            [
                _check("job.poll", False, "skipped because lookup identifiers were invalid"),
                _check("job.reached_done", False, "skipped because lookup identifiers were invalid"),
                _check("job.progress_advanced", False, "skipped because lookup identifiers were invalid"),
            ]
        )

    if isinstance(puuid, str) and puuid:
        history_status, history_body, history_error = _safe_request(
            base_url,
            "GET",
            f"/api/v1/players/{puuid}/history?tz_offset_minutes=0",
        )
        if history_error:
            checks.append(_check("history.request", False, history_error))
        else:
            checks.extend(_prefixed(check_history_response(history_status, history_body, puuid), "first"))
    else:
        checks.append(_check("first.history", False, "skipped because lookup puuid was invalid"))

    second_status, second_body, second_error = _safe_request(
        base_url, "POST", "/api/v1/lookups", {"riot_id": _different_case(riot_id)}
    )
    if second_error:
        checks.append(_check("cache.request", False, second_error))
    else:
        checks.append(
            _check(
                "cache.http_status",
                second_status == 202,
                "second lookup returned 202 Accepted"
                if second_status == 202
                else f"expected second lookup HTTP 202, got {second_status}",
            )
        )
        second_puuid = second_body.get("puuid") if isinstance(second_body, dict) else None
        same_puuid = isinstance(puuid, str) and second_puuid == puuid
        checks.append(
            _check(
                "cache.puuid",
                same_puuid,
                "case-insensitive lookup returned the original puuid"
                if same_puuid
                else "case-insensitive lookup returned a different or missing puuid",
            )
        )

    error_cases = [
        ("invalid_riot_id", "POST", "/api/v1/lookups", {"riot_id": "nohash"}, 400, "invalid_riot_id"),
        ("invalid_request_missing_riot_id", "POST", "/api/v1/lookups", {}, 400, "invalid_request"),
        ("job_not_found", "GET", "/api/v1/jobs/not-a-uuid", None, 404, "job_not_found"),
        (
            "player_not_found",
            "GET",
            "/api/v1/players/definitely-not-a-puuid/history",
            None,
            404,
            "player_not_found",
        ),
        (
            "invalid_timezone",
            "GET",
            f"/api/v1/players/{puuid}/history?tz_offset_minutes=841",
            None,
            400,
            "invalid_request",
        ),
        ("unknown_route", "GET", "/api/v1/nope", None, 404, "invalid_request"),
    ]
    for name, method, path, payload, expected_status, expected_code in error_cases:
        error_status, error_body, error = _safe_request(base_url, method, path, payload)
        if error:
            checks.append(_check(f"{name}.request", False, error))
        else:
            checks.extend(_prefixed(check_error_response(error_status, error_body, expected_status, expected_code), name))
    return checks


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="API origin, for example http://localhost:8000")
    parser.add_argument("--riot-id", required=True, help="Riot ID to verify")
    parser.add_argument("--timeout-seconds", type=float, default=300.0)
    parser.add_argument("--poll-seconds", type=float, default=1.5)
    args = parser.parse_args()
    if args.timeout_seconds < 0:
        parser.error("--timeout-seconds must not be negative")
    if args.poll_seconds <= 0:
        parser.error("--poll-seconds must be greater than zero")
    return args


def main() -> int:
    args = parse_args()
    checks = run_all(args.base_url, args.riot_id, args.timeout_seconds, args.poll_seconds)
    for check in checks:
        result = "PASS" if check.passed else "FAIL"
        print(f"{result} {check.name}: {check.detail}")
    passed = sum(check.passed for check in checks)
    print(f"{passed}/{len(checks)} checks passed")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())

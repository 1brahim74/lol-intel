"""Offline contract tests for scripts/verify_sprint3.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verify_sprint3.py"
_spec = importlib.util.spec_from_file_location("verify_sprint3", SCRIPT)
assert _spec is not None and _spec.loader is not None
verify = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(verify)


def valid_history() -> dict:
    return {
        "puuid": "puuid-1",
        "route": "asia",
        "generated_at": "2026-09-14T03:10:00Z",
        "game_count": 3,
        "no_ranked_games": False,
        "tilt_curve": [
            {"game_index": 1, "games": 2, "wins": 1, "win_rate": 0.5},
            {"game_index": 2, "games": 1, "wins": 1, "win_rate": 1.0},
        ],
        "by_champion": [
            {"champion_id": 157, "games": 2, "wins": 1, "win_rate": 0.5}
        ],
        "by_role": [
            {"role": "MIDDLE", "games": 1, "wins": 1, "win_rate": 1.0}
        ],
        "by_hour": [
            {"hour": 21, "games": 1, "wins": 0, "win_rate": 0.0}
        ],
    }


def all_passed(checks):
    return all(check.passed for check in checks)


def test_valid_history_passes_every_check():
    assert all_passed(verify.check_history_response(200, valid_history(), "puuid-1"))


def test_history_bucket_with_zero_games_fails():
    body = valid_history()
    body["by_role"][0]["games"] = 0
    assert not all_passed(verify.check_history_response(200, body, "puuid-1"))


def test_history_rejects_inconsistent_win_rate():
    body = valid_history()
    body["by_champion"][0]["win_rate"] = 0.51
    assert not all_passed(verify.check_history_response(200, body, "puuid-1"))


def test_history_rejects_hour_24():
    body = valid_history()
    body["by_hour"][0]["hour"] = 24
    assert not all_passed(verify.check_history_response(200, body, "puuid-1"))


def test_history_rejects_unsorted_tilt_curve():
    body = valid_history()
    body["tilt_curve"].reverse()
    assert not all_passed(verify.check_history_response(200, body, "puuid-1"))


def test_history_rejects_missing_contract_key():
    body = valid_history()
    del body["by_role"]
    assert not all_passed(verify.check_history_response(200, body, "puuid-1"))


def test_no_ranked_games_requires_zero_count_and_empty_lists():
    body = valid_history()
    body["no_ranked_games"] = True
    assert not all_passed(verify.check_history_response(200, body, "puuid-1"))


def test_no_ranked_games_with_null_route_and_empty_lists_passes():
    body = valid_history()
    body.update(
        {
            "route": None,
            "game_count": 0,
            "no_ranked_games": True,
            "tilt_curve": [],
            "by_champion": [],
            "by_role": [],
            "by_hour": [],
        }
    )
    assert all_passed(verify.check_history_response(200, body, "puuid-1"))


def test_job_rejects_completed_greater_than_total():
    body = {
        "job_id": "job-1",
        "puuid": "puuid-1",
        "status": "RUNNING",
        "total": 1,
        "completed": 2,
        "error": None,
    }
    assert not all_passed(verify.check_job_response(200, body))


def test_job_rejects_non_contract_status():
    body = {
        "job_id": "job-1",
        "puuid": "puuid-1",
        "status": "STARTED",
        "total": 1,
        "completed": 0,
        "error": None,
    }
    assert not all_passed(verify.check_job_response(200, body))


def test_job_rejects_error_on_done():
    body = {
        "job_id": "job-1",
        "puuid": "puuid-1",
        "status": "DONE",
        "total": 1,
        "completed": 1,
        "error": "internal_error",
    }
    assert not all_passed(verify.check_job_response(200, body))


def test_error_response_rejects_wrong_status_code():
    body = {"error": "job_not_found", "message": "No such job."}
    assert not all_passed(verify.check_error_response(400, body, 404, "job_not_found"))


def test_error_response_rejects_wrong_error_code():
    body = {"error": "player_not_found", "message": "No such job."}
    assert not all_passed(verify.check_error_response(404, body, 404, "job_not_found"))


def test_error_response_rejects_extra_body_keys():
    body = {"error": "job_not_found", "message": "No such job.", "extra": True}
    assert not all_passed(verify.check_error_response(404, body, 404, "job_not_found"))


def test_lookup_rejects_200():
    body = {"job_id": "job-1", "puuid": "puuid-1", "status": "QUEUED"}
    assert not all_passed(verify.check_lookup_response(200, body))

"""Pure parsing of Riot match timelines for Corpus B.

The parser accepts decoded timeline JSON and the four laners selected from the
match summary. It performs no I/O, so fixtures can exercise every rule offline.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

LANE_EVENT_TYPES = frozenset(
    {
        "CHAMPION_KILL",
        "LEVEL_UP",
        "TURRET_PLATE_DESTROYED",
        "WARD_PLACED",
        "BUILDING_KILL",
    }
)
ROLE_TO_LANE = {"TOP": "TOP_LANE", "MIDDLE": "MID_LANE"}
LANING_CAP_S = 840


@dataclass(frozen=True, slots=True)
class TimelineFrameRow:
    match_id: str
    participant_id: int
    minute: int
    total_gold: int
    current_gold: int
    xp: int
    minions_killed: int
    level: int
    pos_x: int | None
    pos_y: int | None


@dataclass(frozen=True, slots=True)
class ItemEventRow:
    match_id: str
    participant_id: int
    ts_ms: int
    item_id: int


@dataclass(frozen=True, slots=True)
class LaneEventRow:
    match_id: str
    ts_ms: int
    event_type: str
    actor_id: int | None
    victim_id: int | None
    pos_x: int | None
    pos_y: int | None
    payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class TimelineRows:
    frames: tuple[TimelineFrameRow, ...]
    item_events: tuple[ItemEventRow, ...]
    lane_events: tuple[LaneEventRow, ...]
    laning_end_s: dict[int, int]


def _int(value: Any, default: int = 0) -> int:
    return int(value) if value is not None else default


def _position(event: Mapping[str, Any]) -> tuple[int | None, int | None]:
    position = event.get("position") or {}
    return position.get("x"), position.get("y")


def _actor_id(event: Mapping[str, Any]) -> int | None:
    event_type = event.get("type")
    key = "creatorId" if event_type == "WARD_PLACED" else "participantId"
    if event_type in {"CHAMPION_KILL", "BUILDING_KILL"}:
        key = "killerId"
    actor = event.get(key)
    return _int(actor) if actor not in (None, 0) else None


def _event_payload(event: Mapping[str, Any]) -> dict[str, Any]:
    extracted = {"type", "timestamp", "participantId", "creatorId", "killerId", "victimId", "position"}
    return {key: value for key, value in event.items() if key not in extracted}


def _laning_end(timeline: Mapping[str, Any], laners: Mapping[int, str]) -> dict[int, int]:
    first_by_lane: dict[str, int] = {}
    for frame in timeline.get("info", {}).get("frames", ()):
        for event in frame.get("events", ()):
            if event.get("type") != "BUILDING_KILL":
                continue
            if event.get("buildingType") != "TOWER_BUILDING":
                continue
            if event.get("towerType") != "OUTER_TURRET":
                continue
            lane = event.get("laneType")
            if lane in ROLE_TO_LANE.values():
                ts_s = _int(event.get("timestamp")) // 1000
                first_by_lane[lane] = min(first_by_lane.get(lane, ts_s), ts_s)
    return {
        participant_id: min(first_by_lane.get(ROLE_TO_LANE.get(role, ""), LANING_CAP_S), LANING_CAP_S)
        for participant_id, role in laners.items()
    }


def parse_timeline(
    timeline: Mapping[str, Any], laners: Mapping[int, str] | Sequence[tuple[int, str]],
) -> TimelineRows:
    """Convert a decoded timeline into rows for the four Corpus B tables.

    ``laners`` maps Riot participant IDs to ``TOP`` or ``MIDDLE``. Participant
    zero is a timeline ghost and is ignored. Duplicate derived minute buckets
    keep the first frame, dropping the partial final frame that collides with it.
    ITEM_UNDO removes the participant's most recent preceding purchase of its
    ``beforeId``; an unresolved undo is harmless and produces no row.
    """
    if not isinstance(laners, Mapping):
        laners = dict(laners)
    laner_ids = {int(pid) for pid in laners if int(pid) > 0}
    info = timeline.get("info", {})
    match_id = str(info.get("gameId") or timeline.get("metadata", {}).get("matchId", ""))
    frames: list[TimelineFrameRow] = []
    seen_minutes: set[tuple[int, int]] = set()
    item_events: list[ItemEventRow] = []
    purchases: dict[int, list[ItemEventRow]] = {}
    lane_events: list[LaneEventRow] = []

    for frame in info.get("frames", ()):
        minute = _int(frame.get("timestamp")) // 60000
        for raw_id, participant in (frame.get("participantFrames") or {}).items():
            participant_id = _int(participant.get("participantId", raw_id))
            key = (participant_id, minute)
            if participant_id not in laner_ids or participant_id <= 0 or key in seen_minutes:
                continue
            seen_minutes.add(key)
            position = participant.get("position") or {}
            frames.append(TimelineFrameRow(
                match_id, participant_id, minute,
                _int(participant.get("totalGold")), _int(participant.get("currentGold")),
                _int(participant.get("xp")),
                _int(participant.get("minionsKilled")) + _int(participant.get("jungleMinionsKilled")),
                _int(participant.get("level")), position.get("x"), position.get("y"),
            ))

        for event in frame.get("events", ()):
            event_type = event.get("type")
            participant_id = _int(event.get("participantId"))
            if event_type == "ITEM_PURCHASED" and participant_id in laner_ids:
                row = ItemEventRow(match_id, participant_id, _int(event.get("timestamp")), _int(event.get("itemId")))
                item_events.append(row)
                purchases.setdefault(participant_id, []).append(row)
            elif event_type == "ITEM_UNDO" and participant_id in laner_ids:
                before_id = _int(event.get("beforeId"))
                prior = purchases.get(participant_id, [])
                for index in range(len(prior) - 1, -1, -1):
                    if prior[index].item_id == before_id:
                        removed = prior.pop(index)
                        item_events.remove(removed)
                        break

            if event_type not in LANE_EVENT_TYPES:
                continue
            actor_id = _actor_id(event)
            victim_id = _int(event.get("victimId")) or None
            if actor_id is None and victim_id not in laner_ids:
                continue
            pos_x, pos_y = _position(event)
            lane_events.append(LaneEventRow(
                match_id, _int(event.get("timestamp")), event_type,
                actor_id, victim_id, pos_x, pos_y, _event_payload(event),
            ))

    return TimelineRows(
        tuple(frames), tuple(item_events), tuple(lane_events), _laning_end(timeline, laners)
    )

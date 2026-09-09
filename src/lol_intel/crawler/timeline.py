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
# BUILDING_KILL / TURRET_PLATE_DESTROYED belong in lane_event by LANE, not by
# actor: D7 ("plates conceded") counts a plate lost in a tracked lane
# regardless of who took it -- a jungler shoving in and taking mid's plate is
# still a mid-lane event, and filtering by killerId membership would drop it
# (verified against the LOW fixture: killerId=8, a non-laner, takes a
# MID_LANE plate that a laner-only filter would silently discard). The other
# lane_event types keep participant-based filtering: a CHAMPION_KILL or
# LEVEL_UP is only relevant here when a tracked laner is the actor or victim.
LANE_TYPED_EVENTS = frozenset({"BUILDING_KILL", "TURRET_PLATE_DESTROYED"})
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
    # Carried at the top level rather than derived from frames[0]/item_events[0]
    # at the point of use: a match with no frame or item rows for the four
    # laners (an edge case, but a real one -- e.g. laner ids that don't match
    # what the timeline actually recorded) would otherwise leave nowhere safe
    # to read match_id from, and IndexError-ing on an empty collection at
    # persistence time is a worse failure than computing this once, here,
    # where it is always available.
    match_id: str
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
    if event_type in {"CHAMPION_KILL", "BUILDING_KILL", "TURRET_PLATE_DESTROYED"}:
        # Riot's real field for these is killerId; there is no participantId
        # on either event type, so the default key silently returned None for
        # every TURRET_PLATE_DESTROYED row before this fix (verified: 17 real
        # plate events in the LOW fixture, 0 previously reaching lane_event).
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
    timeline: Mapping[str, Any],
    laners: Mapping[int, str] | Sequence[tuple[int, str]],
    *,
    match_id: str | None = None,
) -> TimelineRows:
    """Convert a decoded timeline into rows for the four Corpus B tables.

    ``laners`` maps Riot participant IDs to ``TOP`` or ``MIDDLE``. Participant
    zero is a timeline ghost and is ignored. Duplicate derived minute buckets
    keep the first frame, dropping the partial final frame that collides with it.
    ITEM_UNDO removes the participant's most recent preceding purchase of its
    ``beforeId``; an unresolved undo is harmless and produces no row.

    ``lane_events`` are kept by two different rules, because "belongs to a
    tracked lane" means different things for different event types.
    CHAMPION_KILL/LEVEL_UP/WARD_PLACED are personal: kept only when a tracked
    laner is the actor or the victim. BUILDING_KILL/TURRET_PLATE_DESTROYED are
    positional: kept whenever ``laneType`` is TOP or MID, regardless of who
    got the kill -- a jungler taking mid's plate still costs the mid laner
    that plate, and filtering those by actor identity would silently drop it.
    """
    if not isinstance(laners, Mapping):
        laners = dict(laners)
    laner_ids = {int(pid) for pid in laners if int(pid) > 0}
    info = timeline.get("info", {})
    # `metadata.matchId` is the canonical, platform-prefixed id ("EUW1_7963243107")
    # -- the same string crawl_queue, match and lane_matchup all key on.
    # `info.gameId` is a BARE NUMBER (7963243107) with no platform prefix.
    #
    # The original order here was `info.gameId or metadata.matchId`, and since
    # gameId is always present and truthy it always won. Every Corpus B row
    # therefore got a match_id that joins to NOTHING: 4,784 timeline_frame
    # rows, 9,210 lane_event rows and 3,387 item_event rows, all orphaned, and
    # UPDATE_LANING_END silently matched zero rows so laning_end_s stayed NULL
    # across the board. Nothing errored -- the writes all succeeded, against a
    # key no other table uses.
    #
    # `match_id` passed by the caller wins over both: process_batch() knows the
    # exact id it fetched this timeline by, which is authoritative in a way
    # nothing parsed out of the payload can be.
    match_id = str(
        match_id
        or timeline.get("metadata", {}).get("matchId")
        or info.get("gameId", "")
    )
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
            if event_type in LANE_TYPED_EVENTS:
                # Filtered by lane, not by identity -- see LANE_TYPED_EVENTS.
                if event.get("laneType") not in ROLE_TO_LANE.values():
                    continue
                victim_id = None
            else:
                victim_id = _int(event.get("victimId")) or None
                # Filtered by identity: kept only when a tracked laner is the
                # actor or the victim. Checking actor_id membership rather
                # than mere non-None-ness is the fix -- the previous
                # condition kept ANY participant's action (a jungler's
                # LEVEL_UP, a support's WARD_PLACED) as long as *someone* did
                # it, which is everyone, always.
                if actor_id not in laner_ids and victim_id not in laner_ids:
                    continue
            pos_x, pos_y = _position(event)
            lane_events.append(LaneEventRow(
                match_id, _int(event.get("timestamp")), event_type,
                actor_id, victim_id, pos_x, pos_y, _event_payload(event),
            ))

    return TimelineRows(
        match_id, tuple(frames), tuple(item_events), tuple(lane_events),
        _laning_end(timeline, laners),
    )

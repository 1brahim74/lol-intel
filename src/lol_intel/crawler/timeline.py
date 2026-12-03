"""Extract the timeline facts that the product actually serves.

The Riot timeline response is intentionally reduced at ingestion time. The
live product needs item purchases, each lane's end time, and the levels at
which the two lane opponents killed each other; retaining every
minute frame and ward/kill/level event produced two write-only tables that
occupied most of the production database. Raw payload retention, if it is ever
needed, belongs outside PostgreSQL instead of in the serving database.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence, Iterable

ROLE_TO_LANE = {"TOP": "TOP_LANE", "MIDDLE": "MID_LANE"}
LANING_CAP_S = 840


@dataclass(frozen=True, slots=True)
class ItemEventRow:
    match_id: str
    participant_id: int
    ts_ms: int
    item_id: int


@dataclass(frozen=True, slots=True)
class LaneKill:
    """One kill a laner scored on their direct lane opponent before laning ended."""

    killer_level: int
    victim_level: int
    # No assisting participants: the 1v1 the level chart is about. A kill with
    # a jungler's help says more about the gank than about the matchup.
    solo: bool


@dataclass(frozen=True, slots=True)
class TimelineRows:
    # Carried at the top level rather than derived from item_events[0]. A match
    # with no purchases for the selected laner ids still has derived lane-end
    # values to persist.
    match_id: str
    item_events: tuple[ItemEventRow, ...]
    laning_end_s: dict[int, int]
    # Keyed by the killer's participant id. Every laner in laning_end_s gets an
    # entry, empty when they scored none, so "processed, no kills" is distinct
    # from "never processed" once stored.
    lane_kills: dict[int, tuple[LaneKill, ...]] = field(default_factory=dict)


def _int(value: Any, default: int = 0) -> int:
    return int(value) if value is not None else default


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


def _lane_opponents(laners: Mapping[int, str]) -> dict[int, int]:
    """Pair each laner with the same-role laner on the other team.

    Participants 1-5 are one team and 6-10 the other. A role without exactly
    one laner per side has no unambiguous opponent and is left out.
    """
    by_role: dict[str, list[int]] = {}
    for participant_id, role in laners.items():
        by_role.setdefault(role, []).append(participant_id)
    opponents: dict[int, int] = {}
    for ids in by_role.values():
        if len(ids) == 2 and (ids[0] <= 5) != (ids[1] <= 5):
            opponents[ids[0]], opponents[ids[1]] = ids[1], ids[0]
    return opponents


def parse_timeline(
    timeline: Mapping[str, Any],
    laners: Mapping[int, str] | Sequence[tuple[int, str]],
    *,
    match_id: str | None = None,
    item_participants: Iterable[int] = (),
) -> TimelineRows:
    """Reduce a decoded timeline to purchases and derived lane-end values.

    ``laners`` maps Riot participant IDs to ``TOP`` or ``MIDDLE``. Participant
    zero is a timeline ghost and is ignored. ``ITEM_UNDO`` removes the
    participant's most recent preceding purchase of its ``beforeId``; an
    unresolved undo is harmless and produces no row. Raw frames and generic
    events are deliberately not returned because no production read path uses
    them.
    """
    if not isinstance(laners, Mapping):
        laners = dict(laners)
    laner_ids = {int(pid) for pid in laners if int(pid) > 0}
    # Purchases are kept for the laners plus any extra participants the caller
    # names (the junglers, for jungle builds); lane-end values stay laner-only.
    item_ids = laner_ids | {int(pid) for pid in item_participants if int(pid) > 0}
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
    item_events: list[ItemEventRow] = []
    purchases: dict[int, list[ItemEventRow]] = {}
    laning_end = _laning_end(timeline, laners)
    opponents = _lane_opponents(laners)
    levels: dict[int, int] = {}
    lane_kills: dict[int, list[LaneKill]] = {pid: [] for pid in laning_end}

    for frame in info.get("frames", ()):
        for event in frame.get("events", ()):
            event_type = event.get("type")
            participant_id = _int(event.get("participantId"))
            if event_type == "ITEM_PURCHASED" and participant_id in item_ids:
                row = ItemEventRow(match_id, participant_id, _int(event.get("timestamp")), _int(event.get("itemId")))
                item_events.append(row)
                purchases.setdefault(participant_id, []).append(row)
            elif event_type == "LEVEL_UP":
                levels[participant_id] = _int(event.get("level"), 1)
            elif event_type == "CHAMPION_KILL":
                killer = _int(event.get("killerId"))
                victim = _int(event.get("victimId"))
                if (
                    opponents.get(killer) == victim
                    and _int(event.get("timestamp")) // 1000 <= laning_end[killer]
                ):
                    lane_kills[killer].append(LaneKill(
                        levels.get(killer, 1),
                        levels.get(victim, 1),
                        not event.get("assistingParticipantIds"),
                    ))
            elif event_type == "ITEM_UNDO" and participant_id in item_ids:
                before_id = _int(event.get("beforeId"))
                prior = purchases.get(participant_id, [])
                for index in range(len(prior) - 1, -1, -1):
                    if prior[index].item_id == before_id:
                        removed = prior.pop(index)
                        item_events.remove(removed)
                        break

    return TimelineRows(
        match_id,
        tuple(item_events),
        laning_end,
        {pid: tuple(kills) for pid, kills in lane_kills.items()},
    )

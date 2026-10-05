"""Collection and persistence-independent parsing of viewer match history."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Protocol

from lol_intel.crawler import worker
from lol_intel.riot.client import RiotClient, RiotNotFound, RiotUnavailable
from lol_intel.viewer.queues import TRACKED_QUEUE_IDS, mode_for_queue
from lol_intel.viewer.region import RouteCache, resolve_route_detail

PAGE_SIZE = 100
# Small caps keep a first lookup to about a minute. Every uncached game is
# one Riot request on the same budget scoreboards and the crawler use.
DEFAULT_MAX_IDS = 40
FULL_HISTORY_MAX_IDS = 100


@dataclass(frozen=True, slots=True)
class ViewerMatchRow:
    match_id: str
    puuid: str
    platform: str
    champion_id: int
    role: str
    win: bool
    game_start: datetime
    game_duration_s: int
    kills: int = 0
    deaths: int = 0
    assists: int = 0
    total_cs: int = 0
    vision_score: int = 0
    gold_earned: int = 0
    champion_level: int = 0
    item_ids: tuple[int, ...] = ()
    summoner_spell_ids: tuple[int, ...] = ()
    rune_ids: tuple[int, ...] = ()
    details_collected: bool = True
    # Rows stored before queues were recorded are all Ranked Solo/Duo.
    queue_id: int = 420


class ViewerMatchStore(Protocol):
    def known_match_ids(self, puuid: str, match_ids: Iterable[str]) -> set[str]: ...

    def save_many(self, rows: Iterable[ViewerMatchRow]) -> None: ...

    def rows_for(self, puuid: str) -> list[ViewerMatchRow]: ...


class InMemoryViewerMatchStore:
    """In-memory store with the same key semantics as viewer_match."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], ViewerMatchRow] = {}

    def known_match_ids(self, puuid: str, match_ids: Iterable[str]) -> set[str]:
        wanted = set(match_ids)
        return {
            match_id
            for match_id, row_puuid in self.rows
            if row_puuid == puuid and match_id in wanted
        }

    def save_many(self, rows: Iterable[ViewerMatchRow]) -> None:
        for row in rows:
            self.rows.setdefault((row.match_id, row.puuid), row)

    def rows_for(self, puuid: str) -> list[ViewerMatchRow]:
        return [
            row for (match_id, row_puuid), row in self.rows.items()
            if row_puuid == puuid
        ]


def _required(mapping: dict[str, Any], field: str) -> Any:
    if field not in mapping:
        raise RiotUnavailable(f"unexpected match response: missing {field}")
    return mapping[field]


def _required_dict(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise RiotUnavailable(
            f"unexpected match response: {field} must be a dict, "
            f"got {type(value).__name__}"
        )
    return value


def _integer(mapping: dict[str, Any], field: str, default: int = 0) -> int:
    value = mapping.get(field, default)
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def _positive_ids(values: Iterable[Any]) -> tuple[int, ...]:
    ids: list[int] = []
    for value in values:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            continue
        if parsed > 0:
            ids.append(parsed)
    return tuple(ids)


def _rune_ids(participant: dict[str, Any]) -> tuple[int, ...]:
    perks = participant.get("perks")
    if not isinstance(perks, dict):
        return ()
    styles = perks.get("styles")
    if not isinstance(styles, list):
        return ()
    values: list[Any] = []
    for style in styles:
        if not isinstance(style, dict):
            continue
        selections = style.get("selections")
        if not isinstance(selections, list):
            continue
        values.extend(
            selection.get("perk")
            for selection in selections
            if isinstance(selection, dict)
        )
    return _positive_ids(values)


def rows_from_summary(body: Any, target_puuid: str) -> list[ViewerMatchRow]:
    """Turn a tracked-mode summary into one detail row for the requesting player."""
    if not isinstance(body, dict):
        raise RiotUnavailable(
            "unexpected match response: expected dict, "
            f"got {type(body).__name__}"
        )

    metadata = _required_dict(_required(body, "metadata"), "metadata")
    info = _required_dict(_required(body, "info"), "info")
    match_id = _required(metadata, "matchId")
    platform = _required(info, "platformId")
    queue_id = _required(info, "queueId")
    participants = _required(info, "participants")
    started_ms = _required(info, "gameStartTimestamp")
    _required(info, "gameDuration")

    if not isinstance(match_id, str) or not match_id:
        raise RiotUnavailable("unexpected match response: invalid matchId")
    if not isinstance(platform, str) or not platform:
        raise RiotUnavailable("unexpected match response: invalid platformId")
    if not isinstance(participants, list):
        raise RiotUnavailable(
            "unexpected match response: participants must be a list"
        )
    try:
        queue_id = int(queue_id)
        duration = worker.duration_seconds(info)
        started = datetime.fromtimestamp(int(started_ms) / 1000, tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError) as exc:
        raise RiotUnavailable(
            "unexpected match response: invalid game timing or queueId"
        ) from exc

    # These checks intentionally happen before participant field extraction: a
    # normal summary for another queue/remake is a valid response, but has no
    # viewer-history rows to create.
    if mode_for_queue(queue_id) is None or duration < worker.MIN_DURATION_S:
        return []

    for index, participant in enumerate(participants):
        participant = _required_dict(participant, f"participants[{index}]")
        if participant.get("gameEndedInEarlySurrender") is True:
            return []

    for index, participant_value in enumerate(participants):
        participant = _required_dict(participant_value, f"participants[{index}]")
        participant_puuid = _required(participant, "puuid")
        if participant_puuid != target_puuid:
            continue
        champion_id = _required(participant, "championId")
        win = _required(participant, "win")
        if not isinstance(participant_puuid, str) or not participant_puuid:
            raise RiotUnavailable(
                f"unexpected match response: invalid participants[{index}].puuid"
            )
        try:
            champion_id = int(champion_id)
        except (TypeError, ValueError) as exc:
            raise RiotUnavailable(
                f"unexpected match response: invalid participants[{index}].championId"
            ) from exc
        return [
            ViewerMatchRow(
                match_id=match_id,
                puuid=participant_puuid,
                platform=platform.lower(),
                champion_id=champion_id,
                role=participant.get("teamPosition") or "UNKNOWN",
                win=bool(win),
                game_start=started,
                game_duration_s=duration,
                kills=_integer(participant, "kills"),
                deaths=_integer(participant, "deaths"),
                assists=_integer(participant, "assists"),
                total_cs=(
                    _integer(participant, "totalMinionsKilled")
                    + _integer(participant, "neutralMinionsKilled")
                ),
                vision_score=_integer(participant, "visionScore"),
                gold_earned=_integer(participant, "goldEarned"),
                champion_level=_integer(participant, "champLevel"),
                item_ids=_positive_ids(
                    participant.get(f"item{slot}", 0) for slot in range(7)
                ),
                summoner_spell_ids=_positive_ids(
                    (participant.get("summoner1Id"), participant.get("summoner2Id"))
                ),
                rune_ids=_rune_ids(participant),
                details_collected=True,
                queue_id=queue_id,
            )
        ]
    raise RiotUnavailable("unexpected match response: requesting player is absent")


def match_detail_from_summary(
    body: Any, *, expected_match_id: str, viewer_puuid: str
) -> dict[str, Any]:
    """Build an ephemeral scoreboard; callers must not persist this response."""
    if not isinstance(body, dict):
        raise RiotUnavailable("unexpected match response: expected dict")
    metadata = _required_dict(_required(body, "metadata"), "metadata")
    info = _required_dict(_required(body, "info"), "info")
    match_id = _required(metadata, "matchId")
    participants = _required(info, "participants")
    if match_id != expected_match_id or not isinstance(participants, list):
        raise RiotUnavailable("unexpected match response: invalid scoreboard")

    try:
        queue_id = int(info.get("queueId"))
    except (TypeError, ValueError):
        queue_id = 0
    mode = mode_for_queue(queue_id)

    teams: dict[int, dict[str, Any]] = {}
    for index, participant_value in enumerate(participants):
        participant = _required_dict(participant_value, f"participants[{index}]")
        participant_puuid = participant.get("puuid")
        try:
            team_id = int(participant.get("teamId"))
            champion_id = int(_required(participant, "championId"))
        except (TypeError, ValueError) as exc:
            raise RiotUnavailable("unexpected match response: invalid participant") from exc

        game_name = participant.get("riotIdGameName")
        tag_line = participant.get("riotIdTagline")
        riot_id = (
            f"{game_name}#{tag_line}"
            if isinstance(game_name, str) and game_name and isinstance(tag_line, str) and tag_line
            else None
        )
        entry = {
            "puuid": participant_puuid if participant_puuid == viewer_puuid else None,
            "riot_id": riot_id,
            "is_viewer": participant_puuid == viewer_puuid,
            "champion_id": champion_id,
            "champion_level": _integer(participant, "champLevel"),
            "role": participant.get("teamPosition") or "UNKNOWN",
            "kills": _integer(participant, "kills"),
            "deaths": _integer(participant, "deaths"),
            "assists": _integer(participant, "assists"),
            "damage_to_champions": _integer(participant, "totalDamageDealtToChampions"),
            "gold_earned": _integer(participant, "goldEarned"),
            "total_cs": (
                _integer(participant, "totalMinionsKilled")
                + _integer(participant, "neutralMinionsKilled")
            ),
            "vision_score": _integer(participant, "visionScore"),
            "item_ids": list(
                _positive_ids(participant.get(f"item{slot}", 0) for slot in range(7))
            ),
            "summoner_spell_ids": list(
                _positive_ids(
                    (participant.get("summoner1Id"), participant.get("summoner2Id"))
                )
            ),
            "rune_ids": list(_rune_ids(participant)),
        }
        placement = None
        if mode == "arena":
            # Arena is eight duos, not two sides: group by duo and rank by
            # finishing place.
            duo = participant.get("playerSubteamId")
            if isinstance(duo, int) and not isinstance(duo, bool) and duo > 0:
                team_id = duo
            raw_place = participant.get("subteamPlacement", participant.get("placement"))
            if isinstance(raw_place, int) and not isinstance(raw_place, bool) and raw_place > 0:
                placement = raw_place
        team = teams.setdefault(
            team_id,
            {
                "team_id": team_id,
                "win": bool(participant.get("win")),
                "placement": placement,
                "participants": [],
            },
        )
        team["participants"].append(entry)

    return {
        "match_id": match_id,
        "game_start": datetime.fromtimestamp(
            int(_required(info, "gameStartTimestamp")) / 1000, tz=timezone.utc
        ).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "game_duration_s": worker.duration_seconds(info),
        "queue_id": queue_id,
        "mode": mode,
        "teams": sorted(
            teams.values(),
            key=lambda team: (team["placement"] is None, team["placement"] or 0, team["team_id"]),
        ),
    }


@dataclass(frozen=True, slots=True)
class CollectResult:
    route: str | None
    total: int
    fetched: int
    reused: int
    other_queue_games: bool = False


def _match_ids_url(
    route: str, puuid: str, start: int, count: int, queue_id: int
) -> str:
    return (
        f"https://{route}.api.riotgames.com/lol/match/v5/matches/"
        f"by-puuid/{puuid}/ids?queue={queue_id}&start={start}&count={count}"
    )


def _match_number(match_id: str) -> int:
    """Platform match counter ("EUW1_7969390917" -> 7969390917); newer is larger."""
    try:
        return int(match_id.rsplit("_", 1)[1])
    except (IndexError, ValueError):
        return 0


def _collect_match_ids(
    client: RiotClient, route: str, puuid: str, cap: int
) -> list[str]:
    """Newest `cap` match ids across every tracked queue.

    The id endpoint filters by one queue at a time, and asking for every queue
    at once would spend a full match request on each Normal or Quickplay game
    just to learn Deep History skips it. One cheap id request per tracked
    queue costs far less. Ids are merged newest-first by their match counter,
    which is exact within a platform (an account's games almost always are).
    First-seen order breaks ties, so ids with no counter keep Riot's own order.
    """
    found: dict[str, None] = {}
    for queue_id in TRACKED_QUEUE_IDS:
        for start in range(0, cap, PAGE_SIZE):
            count = min(PAGE_SIZE, cap - start)
            body = client.get(
                region=route,
                method="match-v5.getMatchIdsByPUUID",
                url=_match_ids_url(route, puuid, start, count, queue_id),
            )
            if not isinstance(body, list):
                raise RiotUnavailable(
                    "unexpected match-id response body: expected list, "
                    f"got {type(body).__name__}"
                )
            for match_id in body[:count]:
                found.setdefault(str(match_id), None)
            if len(body) < count:
                break
    return sorted(found, key=_match_number, reverse=True)[:cap]


def collect_history(
    client: RiotClient,
    route_cache: RouteCache,
    store: ViewerMatchStore,
    puuid: str,
    tag_line: str,
    *,
    full_history: bool = False,
    progress: Callable[[int, int], None] | None = None,
) -> CollectResult:
    """Discover and persist a viewer's summaries on the resolved route."""
    resolution = resolve_route_detail(client, route_cache, puuid, tag_line)
    route = resolution.route
    if route is None:
        return CollectResult(
            route=None,
            total=0,
            fetched=0,
            reused=0,
            other_queue_games=resolution.other_queue_games,
        )

    cap = FULL_HISTORY_MAX_IDS if full_history else DEFAULT_MAX_IDS
    match_ids = _collect_match_ids(client, route, puuid, cap)

    total = len(match_ids)
    # Reuse is deliberately scoped to this viewer. We no longer save the other
    # nine players from a match merely because one Riot ID was looked up.
    known = store.known_match_ids(puuid, match_ids) if match_ids else set()
    reused = 0
    fetched = 0
    completed = 0

    for match_id in match_ids:
        try:
            if match_id in known:
                reused += 1
                continue
            try:
                body = client.get(
                    region=route,
                    method="match-v5.getMatch",
                    url=(
                        f"https://{route}.api.riotgames.com/lol/match/v5/"
                        f"matches/{match_id}"
                    ),
                )
            except RiotNotFound:
                continue
            if not isinstance(body, dict):
                raise RiotUnavailable(
                    "unexpected match summary body: expected dict, "
                    f"got {type(body).__name__}"
                )
            store.save_many(rows_from_summary(body, puuid))
            fetched += 1
        finally:
            completed += 1
            if progress is not None:
                progress(completed, total)

    return CollectResult(
        route=route,
        total=total,
        fetched=fetched,
        reused=reused,
        # The route exists because the account has games; none are in a tracked
        # mode (Normals, Quickplay, URF...).
        other_queue_games=total == 0,
    )

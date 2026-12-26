"""Automatically import upcoming fixtures for the seven tracked clubs from ESPN."""

import json
import logging
import sqlite3
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

FIXTURE_SYNC_INTERVAL_SEC = 3600
FIXTURE_SYNC_RETRY_SEC = 300
FIXTURE_DAYS_AHEAD = 45
FIXTURE_DAYS_BACK = 7

_lock = threading.Lock()
_next_sync: dict[str, float] = {}

_HOSTS = (
    "https://site.api.espn.com",
    "https://site.web.api.espn.com",
)


def competition_of(label: str | None) -> str | None:
    from league_season import (
        CHAMPIONS_LEAGUE_LABEL,
        LOCAL_LA_LIGA_LABEL,
        LOCAL_PL_LABEL,
    )

    for competition in (
        CHAMPIONS_LEAGUE_LABEL,
        LOCAL_LA_LIGA_LABEL,
        LOCAL_PL_LABEL,
    ):
        if competition in (label or ""):
            return competition
    return None


def _leagues() -> dict[str, str]:
    from league_season import (
        CHAMPIONS_LEAGUE_LABEL,
        LOCAL_LA_LIGA_LABEL,
        LOCAL_PL_LABEL,
    )

    return {
        "eng.1": LOCAL_PL_LABEL,
        "esp.1": LOCAL_LA_LIGA_LABEL,
        "uefa.champions": CHAMPIONS_LEAGUE_LABEL,
    }


_cache: dict[str, tuple[float, list[sqlite3.Row]]] = {}


def _imported_rows() -> list[sqlite3.Row]:
    import database

    key = str(database.DATABASE_PATH)
    cached = _cache.get(key)
    now = time.monotonic()
    if cached is not None and now - cached[0] < 5:
        return cached[1]
    with database.get_db() as conn:
        try:
            rows = conn.execute(
                "SELECT * FROM imported_fixtures ORDER BY kickoff_utc, espn_id"
            ).fetchall()
        except sqlite3.OperationalError as exc:
            if "no such table" in str(exc):
                return []
            raise
    _cache.clear()
    _cache[key] = (now, rows)
    return rows


def _duplicates_static(home: str, away: str, kickoff: str, competition: str, static) -> bool:
    for fixture in static:
        if (fixture.home, fixture.away) != (home, away):
            continue
        existing_competition = competition_of(fixture.group)
        if existing_competition and existing_competition != competition:
            continue
        delta = abs(
            datetime.fromisoformat(fixture.kickoff_utc)
            - datetime.fromisoformat(kickoff)
        )
        if delta <= timedelta(days=30):
            return True
    return False


def all_league_fixtures() -> list:
    """Static season calendar plus fixtures imported automatically from ESPN."""
    from league_season import LEAGUE_SEASON_FIXTURES, LEAGUE_TEAMS, LeagueFixture

    fixtures = list(LEAGUE_SEASON_FIXTURES)
    for row in _imported_rows():
        home, away = row["home_team"], row["away_team"]
        kickoff, competition = row["kickoff_utc"], row["competition"]
        if _duplicates_static(home, away, kickoff, competition, LEAGUE_SEASON_FIXTURES):
            continue
        club = home if home in LEAGUE_TEAMS else away
        fixtures.append(
            LeagueFixture(
                home=home,
                away=away,
                date=kickoff[:10],
                group=competition,
                kickoff_utc=kickoff,
                club=club,
            )
        )
    return fixtures


def closest_fixture(fixtures: list, kickoff_at: str | None):
    """Choose between distinct meetings of the same home and away teams."""
    from worldcup2026 import safe_kickoff_datetime

    if not fixtures:
        return None
    competition = competition_of(kickoff_at)
    candidates = [
        f for f in fixtures
        if competition and competition_of(f.group) == competition
    ] or fixtures
    kickoff = safe_kickoff_datetime(kickoff_at)
    if kickoff is None:
        return candidates[0]
    if kickoff.tzinfo is not None:
        kickoff = kickoff.astimezone(timezone.utc).replace(tzinfo=None)
    return min(
        candidates,
        key=lambda f: abs(datetime.fromisoformat(f.kickoff_utc) - kickoff),
    )


def cancelled_fixture_keys() -> set[tuple[str, str, str]]:
    return {
        (row["home_team"], row["away_team"], f'{row["kickoff_utc"]} · {row["competition"]}')
        for row in _imported_rows()
        if row["cancelled"]
    }


def is_cancelled_fixture(match) -> bool:
    return (match.home_team, match.away_team, match.kickoff_at) in cancelled_fixture_keys()


def _fetch_month(league: str, month: str) -> list[dict] | None:
    last_error = None
    for host in _HOSTS:
        url = (
            f"{host}/apis/site/v2/sports/soccer/{league}/scoreboard"
            f"?dates={month}&limit=1000"
        )
        request = urllib.request.Request(
            url,
            headers={"Accept": "application/json", "Accept-Language": "en-US,en;q=0.9"},
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                payload = json.load(response)
            events = payload.get("events")
            if not isinstance(events, list):
                raise ValueError("ESPN response has no events list")
            return events
        except Exception as exc:
            last_error = exc
    logger.warning("ESPN fixture fetch failed for %s %s: %s", league, month, last_error)
    return None


def _parse_event(event: dict, competition: str) -> tuple | None:
    from league_season import LEAGUE_TEAMS
    from results_sync import _english_to_arabic

    try:
        comp = (event.get("competitions") or [{}])[0]
        sides = {
            item.get("homeAway"): (item.get("team") or {}).get("displayName") or ""
            for item in comp.get("competitors") or []
        }
        home_en, away_en = sides.get("home", ""), sides.get("away", "")
        if not home_en or not away_en:
            return None
        if any(
            name.strip().lower() in {"tbd", "tba", "to be determined"}
            for name in (home_en, away_en)
        ):
            return None
        home = _english_to_arabic(home_en)
        away = _english_to_arabic(away_en)
        if home not in LEAGUE_TEAMS and away not in LEAGUE_TEAMS:
            return None
        event_id = str(event.get("id") or "")
        raw_date = comp.get("date") or event.get("date")
        if not event_id or not raw_date:
            return None
        kickoff = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
        if kickoff.tzinfo is not None:
            kickoff = kickoff.astimezone(timezone.utc).replace(tzinfo=None)
        statuses = [event.get("status") or {}, comp.get("status") or {}]
        names = {
            str((status.get("type") or {}).get("name") or "").upper()
            for status in statuses
        }
        cancelled = bool(
            names & {"STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_CANCELLED"}
        )
        return (
            event_id,
            home,
            away,
            kickoff.strftime("%Y-%m-%dT%H:%M:%S"),
            competition,
            int(cancelled),
        )
    except (AttributeError, TypeError, ValueError):
        logger.warning("Skipping malformed ESPN fixture")
        return None


def sync_upcoming_fixtures(
    *,
    force: bool = False,
    now: datetime | None = None,
) -> dict[str, int]:
    """Refresh the stored calendar at most hourly; retain saved fixtures on errors."""
    import database
    from league_season import LEAGUE_SEASON_FIXTURES

    key = str(database.DATABASE_PATH)
    if not _lock.acquire(blocking=force):
        return {"added": 0, "updated": 0}
    try:
        if not force and time.monotonic() < _next_sync.get(key, 0):
            return {"added": 0, "updated": 0}

        current = now or datetime.utcnow()
        start = current - timedelta(days=FIXTURE_DAYS_BACK)
        end = current + timedelta(days=FIXTURE_DAYS_AHEAD)
        months = []
        day = start.date().replace(day=1)
        while day <= end.date():
            months.append(day.strftime("%Y%m"))
            day = (day.replace(day=28) + timedelta(days=4)).replace(day=1)

        leagues = _leagues()
        jobs = [(league, month) for league in leagues for month in months]
        with ThreadPoolExecutor(max_workers=6) as pool:
            responses = list(pool.map(lambda job: _fetch_month(*job), jobs))

        added = updated = 0
        failures = sum(response is None for response in responses)
        with database.get_db() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS imported_fixtures (
                    espn_id TEXT PRIMARY KEY,
                    home_team TEXT NOT NULL,
                    away_team TEXT NOT NULL,
                    kickoff_utc TEXT NOT NULL,
                    competition TEXT NOT NULL,
                    cancelled INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            existing = {
                row["espn_id"]: row
                for row in conn.execute("SELECT * FROM imported_fixtures").fetchall()
            }
            for (league, _), events in zip(jobs, responses):
                for event in events or []:
                    parsed = _parse_event(event, leagues[league])
                    if parsed is None:
                        continue
                    event_id, home, away, kickoff, competition, cancelled = parsed
                    kickoff_dt = datetime.fromisoformat(kickoff)
                    previous = existing.get(event_id)
                    if previous is None:
                        if not (start <= kickoff_dt <= end):
                            continue
                        if cancelled:
                            continue
                        if _duplicates_static(
                            home, away, kickoff, competition, LEAGUE_SEASON_FIXTURES
                        ):
                            continue
                        # Avoid importing the historical part of the static calendar.
                        if kickoff_dt < datetime(2026, 12, 22):
                            continue
                        conn.execute(
                            """
                            INSERT INTO imported_fixtures
                                (espn_id, home_team, away_team, kickoff_utc,
                                 competition, cancelled)
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            parsed,
                        )
                        existing[event_id] = conn.execute(
                            "SELECT * FROM imported_fixtures WHERE espn_id = ?",
                            (event_id,),
                        ).fetchone()
                        added += 1
                    else:
                        old = (
                            previous["home_team"],
                            previous["away_team"],
                            previous["kickoff_utc"],
                            previous["competition"],
                            previous["cancelled"],
                        )
                        new = (home, away, kickoff, competition, cancelled)
                        if old == new:
                            continue
                        # Keep recorded results and their original fixture intact.
                        finished = conn.execute(
                            """
                            SELECT 1 FROM matches
                            WHERE home_team = ? AND away_team = ? AND kickoff_at = ?
                              AND home_score IS NOT NULL AND away_score IS NOT NULL
                            """,
                            (
                                previous["home_team"],
                                previous["away_team"],
                                f'{previous["kickoff_utc"]} · {previous["competition"]}',
                            ),
                        ).fetchone()
                        if finished:
                            continue
                        if (previous["home_team"], previous["away_team"]) != (home, away):
                            # Preserve the existing match and predictions if ESPN
                            # unexpectedly changes the participants.
                            logger.warning(
                                "ESPN fixture %s changed teams; keeping saved teams",
                                event_id,
                            )
                            continue
                        conn.execute(
                            """
                            UPDATE imported_fixtures
                            SET kickoff_utc = ?, competition = ?, cancelled = ?
                            WHERE espn_id = ?
                            """,
                            (kickoff, competition, cancelled, event_id),
                        )
                        existing[event_id] = conn.execute(
                            "SELECT * FROM imported_fixtures WHERE espn_id = ?",
                            (event_id,),
                        ).fetchone()
                        updated += 1

        _cache.clear()
        missing = False
        with database.get_db() as conn:
            for row in conn.execute("SELECT home_team, away_team FROM imported_fixtures"):
                found = conn.execute(
                    "SELECT 1 FROM matches WHERE home_team = ? AND away_team = ? LIMIT 1",
                    (row["home_team"], row["away_team"]),
                ).fetchone()
                if not found:
                    missing = True
                    break
        if added or updated or missing:
            database.seed_league_season_matches()
            database.sync_match_open_flags()

        interval = FIXTURE_SYNC_RETRY_SEC if failures else FIXTURE_SYNC_INTERVAL_SEC
        _next_sync[key] = time.monotonic() + interval
        if added or updated:
            logger.info(
                "ESPN fixture sync: added=%d updated=%d failed_requests=%d",
                added,
                updated,
                failures,
            )
        return {"added": added, "updated": updated}
    finally:
        _lock.release()


def refresh_upcoming_fixtures(*, force: bool = False) -> None:
    """Best-effort wrapper for startup, background jobs, and user commands."""
    try:
        sync_upcoming_fixtures(force=force)
    except Exception:
        logger.exception("Automatic fixture sync failed")

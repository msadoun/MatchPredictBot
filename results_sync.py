import json
import logging
import re
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timedelta

from database import get_db, get_match, set_match_result
from teams_ar import TEAM_EN_TO_AR

logger = logging.getLogger(__name__)

ESPN_SCOREBOARD_URL = (
    "https://site.api.espn.com/apis/site/v2/sports/soccer/{league}/scoreboard?dates={date}"
)  # kept for tests / callers; fetch uses _ESPN_SCOREBOARD_URLS
WORLD_CUP_LEAGUE = "fifa.world"

_scoreboard_cache: dict[str, list[dict]] = {}


def clear_scoreboard_cache() -> None:
    _scoreboard_cache.clear()


TEAM_ALIASES: dict[str, str] = {
    "United States": "USA",
    "Turkey": "Turkiye",
    "Türkiye": "Turkiye",
    "Turkiye": "Turkiye",
    "Curaçao": "Curacao",
    "Korea Republic": "South Korea",
    "Côte d'Ivoire": "Ivory Coast",
    "Cote d'Ivoire": "Ivory Coast",
    "Cabo Verde": "Cape Verde",
    "Congo DR": "DR Congo",
    "Bosnia-Herzegovina": "Bosnia and Herzegovina",
    "Bosnia Herzegovina": "Bosnia and Herzegovina",
    # ESPN display names → canonical keys in teams_ar
    "Athletic Club": "Athletic Bilbao",
    "Tottenham Hotspur": "Tottenham",
    "Tottenham Hotspur FC": "Tottenham",
    "Newcastle United": "Newcastle",
    "Brighton & Hove Albion": "Brighton",
    "Brighton and Hove Albion": "Brighton",
    "Wolverhampton Wanderers": "Wolves",
    "West Ham United": "West Ham",
    "Leeds United": "Leeds United",
    "AFC Bournemouth": "Bournemouth",
    "Atlético Madrid": "Atletico Madrid",
    "Atlético de Madrid": "Atletico Madrid",
    "Atletico de Madrid": "Atletico Madrid",
    "Celta de Vigo": "Celta",
    "RC Celta de Vigo": "Celta",
    "Manchester United FC": "Manchester United",
    "Manchester City FC": "Manchester City",
    "Liverpool FC": "Liverpool",
    "Arsenal FC": "Arsenal",
    "Chelsea FC": "Chelsea",
    "Crystal Palace FC": "Crystal Palace",
    "Nottingham Forest FC": "Nottingham Forest",
    "Ipswich Town FC": "Ipswich",
    "Hull City AFC": "Hull",
    "Coventry City FC": "Coventry",
    "Sporting Clube de Portugal": "Sporting CP",
    "Sporting Lisbon": "Sporting CP",
    "Paris Saint-Germain FC": "Paris Saint-Germain",
    "Inter": "Inter Milan",
    "Internazionale": "Inter Milan",
    "FC Bayern München": "Bayern Munich",
    "Bayern München": "Bayern Munich",
    "Borussia Dortmund BVB": "Borussia Dortmund",
    "Real Madrid CF": "Real Madrid",
    "FC Barcelona": "Barcelona",
    "LASK Linz": "LASK",
    "Sabah FK": "Sabah",
    "Sabah FC": "Sabah",
    "AS Roma": "AS Roma",
    "Roma": "AS Roma",
}


def _strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFD", text)
    return "".join(char for char in normalized if unicodedata.category(char) != "Mn")


def _normalize_espn_team_name(name: str) -> str:
    """Strip common club prefixes/suffixes so ESPN labels match TEAM_EN_TO_AR."""
    text = _strip_accents(name.strip())
    for prefix in ("AFC ", "FC ", "CF ", "SC ", "FK ", "SK "):
        if text.upper().startswith(prefix):
            text = text[len(prefix) :]
            break
    text = re.sub(r"\s+(FK|FC|CF|AFC|SC|SK)$", "", text, flags=re.IGNORECASE)
    return text.strip()


def _canonical_english_team(name: str) -> str:
    candidates = [name, _normalize_espn_team_name(name)]
    for candidate in candidates:
        if candidate in TEAM_ALIASES:
            return TEAM_ALIASES[candidate]
    normalized = _normalize_espn_team_name(name)
    if normalized in TEAM_ALIASES:
        return TEAM_ALIASES[normalized]
    return normalized


def _english_to_arabic(name: str) -> str:
    from teams_ar import canonical_team_name

    canonical = _canonical_english_team(name)
    if canonical in TEAM_EN_TO_AR:
        return canonical_team_name(TEAM_EN_TO_AR[canonical])

    normalized = canonical.replace("-", " ").strip().lower()
    for english, arabic in TEAM_EN_TO_AR.items():
        english_norm = english.replace("-", " ").strip().lower()
        if english_norm == normalized:
            return canonical_team_name(arabic)
    return canonical_team_name(TEAM_EN_TO_AR.get(canonical, canonical))


def _status_blob_is_finished(status: dict | None) -> bool:
    if not status:
        return False
    type_info = status.get("type") or {}
    if type_info.get("completed"):
        return True
    state = str(type_info.get("state") or "").lower()
    name = str(type_info.get("name") or type_info.get("description") or "").lower()
    if state in {"post", "final", "status_final"}:
        return True
    if "final" in name or "full time" in name or "full-time" in name:
        return True
    if name in {"ft", "status_full_time"}:
        return True
    detail = str(
        status.get("detail")
        or type_info.get("detail")
        or type_info.get("shortDetail")
        or ""
    ).lower()
    return detail in {"ft", "full time", "full-time", "final"}


def _event_is_finished(event: dict) -> bool:
    """True when ESPN marks the fixture complete (event or competition status)."""
    if _status_blob_is_finished(event.get("status")):
        return True
    competition = (event.get("competitions") or [{}])[0]
    return _status_blob_is_finished(competition.get("status"))


def _scoreboard_leagues_for_match(
    kickoff_at: str | None,
    *,
    home_team: str | None = None,
    away_team: str | None = None,
) -> list[str]:
    """Pick ESPN competition slug(s) for a fixture kickoff label / teams."""
    from league_season import (
        CHAMPIONS_LEAGUE_LABEL,
        LEAGUE_TEAMS,
        LOCAL_LA_LIGA_LABEL,
        LOCAL_PL_LABEL,
    )
    from teams_ar import canonical_team_name

    leagues: list[str] = []
    label = kickoff_at or ""
    if LOCAL_LA_LIGA_LABEL in label:
        leagues.append("esp.1")
    if LOCAL_PL_LABEL in label:
        leagues.append("eng.1")
    if CHAMPIONS_LEAGUE_LABEL in label:
        leagues.append("uefa.champions")
    if leagues:
        return leagues

    # Kickoff text missing a competition label (common on older/manual rows):
    # still poll domestic + UCL boards when either side is a tracked club.
    tracked = set(LEAGUE_TEAMS)
    sides = {
        canonical_team_name(home_team or ""),
        canonical_team_name(away_team or ""),
    }
    if sides & tracked:
        return ["esp.1", "eng.1", "uefa.champions"]
    return [WORLD_CUP_LEAGUE]


def active_scoreboard_leagues() -> list[str]:
    """Leagues polled on each background sync — always include domestic + UCL."""
    return ["esp.1", "eng.1", "uefa.champions", WORLD_CUP_LEAGUE]


_ESPN_SCOREBOARD_URLS = (
    "https://site.api.espn.com/apis/site/v2/sports/soccer/{league}/scoreboard?dates={date}",
    "https://site.web.api.espn.com/apis/site/v2/sports/soccer/{league}/scoreboard?dates={date}",
)


def _fetch_scoreboard_json(date_yyyymmdd: str, league: str) -> dict | None:
    """Fetch ESPN scoreboard JSON, trying alternate hosts on failure."""
    last_exc: Exception | None = None
    for template in _ESPN_SCOREBOARD_URLS:
        url = template.format(league=league, date=date_yyyymmdd)
        request = urllib.request.Request(
            url,
            headers={
                "Accept": "application/json",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_exc = exc
            continue
    logger.warning(
        "ESPN scoreboard fetch failed for %s %s: %s",
        league,
        date_yyyymmdd,
        last_exc,
    )
    return None


def _fetch_scoreboard(date_yyyymmdd: str, league: str) -> list[dict]:
    cache_key = f"{league}:{date_yyyymmdd}"
    if cache_key in _scoreboard_cache:
        return _scoreboard_cache[cache_key]

    payload = _fetch_scoreboard_json(date_yyyymmdd, league)
    if payload is None:
        _scoreboard_cache[cache_key] = []
        return []

    finished: list[dict] = []
    for event in payload.get("events", []):
        if not _event_is_finished(event):
            continue
        competition = (event.get("competitions") or [{}])[0]
        competitors = competition.get("competitors") or []
        if len(competitors) != 2:
            continue
        by_side = {item.get("homeAway"): item for item in competitors}
        home = by_side.get("home")
        away = by_side.get("away")
        if not home or not away:
            continue
        try:
            home_score = int(home.get("score") or 0)
            away_score = int(away.get("score") or 0)
        except (TypeError, ValueError):
            continue
        home_name = (home.get("team") or {}).get("displayName") or ""
        away_name = (away.get("team") or {}).get("displayName") or ""
        if not home_name or not away_name:
            continue
        finished.append(
            {
                "date": f"{date_yyyymmdd[:4]}-{date_yyyymmdd[4:6]}-{date_yyyymmdd[6:8]}",
                "home_ar": _english_to_arabic(home_name),
                "away_ar": _english_to_arabic(away_name),
                "home_score": home_score,
                "away_score": away_score,
                "league": league,
            }
        )
    _scoreboard_cache[cache_key] = finished
    return finished


def _kickoff_date_prefixes(iso_date: str) -> list[str]:
    """ISO date and ±1 day — covers timezone / label drift on kickoff_at."""
    day = datetime.strptime(iso_date, "%Y-%m-%d").date()
    return [
        (day + timedelta(days=offset)).isoformat()
        for offset in (-1, 0, 1)
    ]


def _find_match_ids(home_ar: str, away_ar: str, iso_date: str) -> list[int]:
    """All DB fixtures that correspond to one ESPN finished result.

    Duplicate same-day rows (e.g. after kickoff corrections) must all receive
    the score — otherwise predictions on the non-primary id stay pending.
    """
    from teams_ar import canonical_team_name
    from worldcup2026 import match_day_date, safe_kickoff_datetime

    home_ar = canonical_team_name(home_ar)
    away_ar = canonical_team_name(away_ar)
    found: list[int] = []
    seen: set[int] = set()
    near_dates = set(_kickoff_date_prefixes(iso_date))

    def _add(match_id: int) -> None:
        if match_id not in seen:
            seen.add(match_id)
            found.append(match_id)

    with get_db() as conn:
        for home, away in ((home_ar, away_ar), (away_ar, home_ar)):
            for date_prefix in near_dates:
                rows = conn.execute(
                    """
                    SELECT id FROM matches
                    WHERE home_team = ? AND away_team = ? AND kickoff_at LIKE ?
                    ORDER BY id
                    """,
                    (home, away, f"{date_prefix}%"),
                ).fetchall()
                for row in rows:
                    _add(int(row["id"]))

            rows = conn.execute(
                """
                SELECT id, kickoff_at, home_score, away_score FROM matches
                WHERE home_team = ? AND away_team = ?
                ORDER BY id
                """,
                (home, away),
            ).fetchall()
            unscored_near: list[int] = []
            for row in rows:
                kickoff = row["kickoff_at"]
                if not kickoff:
                    continue
                try:
                    day = match_day_date(kickoff)
                except (ValueError, TypeError):
                    # kickoff_at may be "2026-12-05 12:30:00" without T / label.
                    parsed = safe_kickoff_datetime(kickoff.replace(" ", "T", 1))
                    day = parsed.date().isoformat() if parsed else None
                if day in near_dates:
                    _add(int(row["id"]))
                    if row["home_score"] is None or row["away_score"] is None:
                        unscored_near.append(int(row["id"]))
            # Prefer attaching the result to unfinished near-date rows when the
            # only prior hit was an old finished fixture for the same clubs.
            for match_id in unscored_near:
                _add(match_id)

        if not found:
            from knockout_teams import is_placeholder_team, teams_match_knockout_fixture
            from league_season import LEAGUE_TEAMS

            for date_prefix in near_dates:
                placeholder_rows = conn.execute(
                    """
                    SELECT id, kickoff_at, home_team, away_team
                    FROM matches
                    WHERE kickoff_at LIKE ?
                      AND (home_score IS NULL OR away_score IS NULL)
                    """,
                    (f"{date_prefix}%",),
                ).fetchall()
                for row in placeholder_rows:
                    if not (
                        is_placeholder_team(row["home_team"])
                        or is_placeholder_team(row["away_team"])
                    ):
                        continue
                    if teams_match_knockout_fixture(
                        home_ar, away_ar, row["kickoff_at"]
                    ):
                        _add(int(row["id"]))

            # Fallback: one side is a tracked club, opponent name still unmatched.
            tracked = set(LEAGUE_TEAMS)
            espn_sides = {home_ar, away_ar}
            club_hits = espn_sides & tracked
            if len(club_hits) == 1:
                club = next(iter(club_hits))
                club_rows = conn.execute(
                    """
                    SELECT id, home_team, away_team, kickoff_at
                    FROM matches
                    WHERE kickoff_at LIKE ?
                      AND (home_team = ? OR away_team = ?)
                      AND (home_score IS NULL OR away_score IS NULL)
                    ORDER BY id
                    """,
                    (f"{iso_date}%", club, club),
                ).fetchall()
                if len(club_rows) == 1:
                    _add(int(club_rows[0]["id"]))
    return found


def _find_match_id(home_ar: str, away_ar: str, iso_date: str) -> int | None:
    ids = _find_match_ids(home_ar, away_ar, iso_date)
    return ids[0] if ids else None


def _result_teams_match_fixture(match, result: dict) -> bool:
    """True when ESPN home/away (either orientation) match this fixture row."""
    from teams_ar import canonical_team_name

    if not match:
        return False
    home_ar = canonical_team_name(result["home_ar"])
    away_ar = canonical_team_name(result["away_ar"])
    sides = {canonical_team_name(match.home_team), canonical_team_name(match.away_team)}
    return sides == {home_ar, away_ar}


def _date_keys_around(iso_date: str) -> list[str]:
    day = datetime.strptime(iso_date, "%Y-%m-%d").date()
    keys: list[str] = []
    for offset in (-1, 0, 1):
        keys.append((day + timedelta(days=offset)).strftime("%Y%m%d"))
    return keys


def _align_espn_result_to_fixture(match, result: dict) -> dict:
    """Swap ESPN home/away scores when they are reversed vs the fixture row."""
    from teams_ar import canonical_team_name

    if not match:
        return result

    home_ar = canonical_team_name(result["home_ar"])
    away_ar = canonical_team_name(result["away_ar"])
    if match.home_team == home_ar and match.away_team == away_ar:
        return result
    if match.home_team == away_ar and match.away_team == home_ar:
        return {
            **result,
            "home_ar": away_ar,
            "away_ar": home_ar,
            "home_score": result["away_score"],
            "away_score": result["home_score"],
        }
    return result


def _orient_espn_result_for_match(match, result: dict) -> tuple[str, str, int, int]:
    """Align ESPN home/away with the fixture slot (group winner vs runner-up, etc.)."""
    from knockout_teams import (
        _fixture_for_kickoff,
        participant_pools_for_placeholder,
    )
    from teams_ar import normalize_team_name

    fixture = _fixture_for_kickoff(match.kickoff_at)
    if not fixture:
        return (
            result["home_ar"],
            result["away_ar"],
            result["home_score"],
            result["away_score"],
        )

    home_ar = normalize_team_name(result["home_ar"])
    away_ar = normalize_team_name(result["away_ar"])
    home_pool = participant_pools_for_placeholder(fixture.home)
    away_pool = participant_pools_for_placeholder(fixture.away)
    if home_pool and away_pool:
        if home_ar in home_pool and away_ar in away_pool:
            return home_ar, away_ar, result["home_score"], result["away_score"]
        if away_ar in home_pool and home_ar in away_pool:
            return away_ar, home_ar, result["away_score"], result["home_score"]

    return home_ar, away_ar, result["home_score"], result["away_score"]


def _iter_scoreboard_results(date_key: str, leagues: list[str]) -> list[dict]:
    results: list[dict] = []
    for league in leagues:
        results.extend(_fetch_scoreboard(date_key, league))
    return results


def restore_match_result_from_espn(match_id: int) -> bool:
    """Import a finished score for one match (used after admin reopen)."""
    from knockout_teams import is_placeholder_team, teams_match_knockout_fixture

    match = get_match(match_id)
    if not match or not match.kickoff_at:
        return False
    if match.home_score is not None and match.away_score is not None:
        return False

    leagues = _scoreboard_leagues_for_match(
        match.kickoff_at,
        home_team=match.home_team,
        away_team=match.away_team,
    )
    date_part = match.kickoff_at.split(" · ", 1)[0].strip()[:10]
    # Normalize "2026-12-05 12:30:00" → date prefix.
    if len(date_part) >= 10 and date_part[4] == "-" and date_part[7] == "-":
        date_part = date_part[:10]
    else:
        from worldcup2026 import safe_kickoff_datetime

        parsed = safe_kickoff_datetime(match.kickoff_at.replace(" ", "T", 1))
        if parsed is None:
            return False
        date_part = parsed.date().isoformat()
    for date_key in _date_keys_around(date_part):
        for result in _iter_scoreboard_results(date_key, leagues):
            found_ids = _find_match_ids(
                result["home_ar"], result["away_ar"], result["date"]
            )
            applies = match_id in found_ids or _result_teams_match_fixture(match, result)
            if not applies:
                if not (
                    is_placeholder_team(match.home_team)
                    or is_placeholder_team(match.away_team)
                ):
                    continue
                if not teams_match_knockout_fixture(
                    result["home_ar"],
                    result["away_ar"],
                    match.kickoff_at,
                ):
                    continue
            aligned = _align_espn_result_to_fixture(match, result)
            home_team, away_team, home_score, away_score = _orient_espn_result_for_match(
                match, aligned
            )
            # Write the score onto every sibling fixture for this result so
            # predictions parked on a duplicate match id are scored too.
            target_ids = found_ids or [match_id]
            if match_id not in target_ids:
                target_ids.append(match_id)
            wrote = False
            for target_id in target_ids:
                target = get_match(target_id) if target_id != match_id else match
                if not target:
                    continue
                if (
                    target.home_score == home_score
                    and target.away_score == away_score
                ):
                    wrote = True
                    continue
                aligned_target = _align_espn_result_to_fixture(target, result)
                t_home, t_away, t_hs, t_as = _orient_espn_result_for_match(
                    target, aligned_target
                )
                updated = set_match_result(
                    target_id,
                    t_hs,
                    t_as,
                    home_team=t_home,
                    away_team=t_away,
                )
                if updated:
                    wrote = True
                    logger.info(
                        "Restored ESPN result for match #%d (%s): %s vs %s %d-%d",
                        target_id,
                        result.get("league", "?"),
                        t_home,
                        t_away,
                        t_hs,
                        t_as,
                    )
            if wrote:
                return True
    return False


def import_results_for_finished_matches() -> int:
    """Import ESPN scores for started matches that still have no result."""
    from worldcup2026 import safe_kickoff_datetime

    now = datetime.utcnow()
    updated = 0
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT id FROM matches
            WHERE kickoff_at IS NOT NULL
              AND (home_score IS NULL OR away_score IS NULL)
            """
        ).fetchall()

    for row in rows:
        match = get_match(int(row["id"]))
        if not match or not match.kickoff_at:
            continue
        kickoff = safe_kickoff_datetime(match.kickoff_at)
        if kickoff is None or kickoff > now:
            continue
        if restore_match_result_from_espn(int(row["id"])):
            updated += 1
    return updated


def restore_missing_override_results() -> int:
    """Re-import ESPN results for admin-reopened matches missing scores."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT id FROM matches
            WHERE predictions_override = 1
              AND is_open = 1
              AND (home_score IS NULL OR away_score IS NULL)
            """
        ).fetchall()
    restored = 0
    for row in rows:
        if restore_match_result_from_espn(int(row["id"])):
            restored += 1
    return restored


def sync_match_results_from_espn(days_back: int = 60, days_ahead: int = 1) -> dict[str, int]:
    today = datetime.utcnow().date()
    updated = 0
    scanned = 0
    skipped = 0
    rescored = 0
    leagues = active_scoreboard_leagues()

    for offset in range(-days_back, days_ahead + 1):
        day = today + timedelta(days=offset)
        date_key = day.strftime("%Y%m%d")
        for result in _iter_scoreboard_results(date_key, leagues):
            scanned += 1
            match_ids = _find_match_ids(
                result["home_ar"], result["away_ar"], result["date"]
            )
            if not match_ids:
                skipped += 1
                logger.debug(
                    "ESPN result not matched (%s): %s vs %s on %s (%d-%d)",
                    result.get("league", "?"),
                    result["home_ar"],
                    result["away_ar"],
                    result["date"],
                    result["home_score"],
                    result["away_score"],
                )
                continue
            for match_id in match_ids:
                match = get_match(match_id)
                if match and match.predictions_override:
                    if match.home_score is not None and match.away_score is not None:
                        continue
                aligned = _align_espn_result_to_fixture(match, result)
                home_team, away_team, home_score, away_score = (
                    _orient_espn_result_for_match(match, aligned)
                    if match
                    else (
                        aligned["home_ar"],
                        aligned["away_ar"],
                        aligned["home_score"],
                        aligned["away_score"],
                    )
                )
                if (
                    match
                    and match.home_score == home_score
                    and match.away_score == away_score
                ):
                    from database import rescore_match_predictions

                    rescored += rescore_match_predictions(match_id)
                    continue
                match = set_match_result(
                    match_id,
                    home_score,
                    away_score,
                    home_team=home_team,
                    away_team=away_team,
                )
                if match:
                    updated += 1
                    logger.info(
                        "ESPN imported match #%d (%s): %s vs %s %d-%d",
                        match_id,
                        result.get("league", "?"),
                        home_team,
                        away_team,
                        home_score,
                        away_score,
                    )

    if skipped:
        logger.info("ESPN sync skipped %d unmatched finished result(s)", skipped)

    return {
        "updated": updated,
        "scanned": scanned,
        "skipped": skipped,
        "rescored": rescored,
    }

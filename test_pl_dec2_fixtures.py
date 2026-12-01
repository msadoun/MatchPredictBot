"""Official PL midweek 2 Dec 2026 fixtures for all five English clubs."""

import importlib
import os
import tempfile
from datetime import datetime

from league_season import CHAMPIONS_LEAGUE_LABEL, LEAGUE_TEAMS, PREMIER_LEAGUE_TEAMS


def _fresh():
    path = tempfile.mktemp(suffix=".db")
    os.environ["DATABASE_PATH"] = path
    import config
    import database as db

    importlib.reload(config)
    importlib.reload(db)
    db.init_db()
    return db


def test_picker_lists_official_pl_midweek_dec2():
    db = _fresh()
    db.seed_league_season_matches()
    now = datetime(2026, 12, 1, 22, 0, 0)
    matches = db.list_next_open_match_per_league_club(now=now)
    pairs = {(m.home_team, m.away_team) for m in matches}

    assert ("تشيلسي", "كريستال بالاس") in pairs
    assert ("ليفربول", "ساندرلاند") in pairs
    assert ("مانشستر سيتي", "ليدز يونايتد") in pairs
    assert ("برنتفورد", "أرسنال") in pairs
    assert ("نيوكاسل", "مانشستر يونايتد") in pairs

    english = {
        team
        for match in matches
        for team in (match.home_team, match.away_team)
        if team in PREMIER_LEAGUE_TEAMS
    }
    assert english == set(PREMIER_LEAGUE_TEAMS)

    assert not any(CHAMPIONS_LEAGUE_LABEL in (m.kickoff_at or "") for m in matches)
    for match in matches:
        assert db.match_accepts_predictions(match, now=now)


def test_chelsea_liverpool_kickoff_is_espn_1230_utc():
    db = _fresh()
    db.seed_league_season_matches()
    match = next(
        m
        for m in db.list_matches(open_only=False, limit=None)
        if m.home_team == "تشيلسي" and m.away_team == "ليفربول"
    )
    assert match.kickoff_at.startswith("2026-12-05T12:30:00")

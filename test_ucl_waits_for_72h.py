"""Champions League appears only inside the 72h window — never via gap-fill."""

import importlib
import os
import tempfile
from datetime import datetime

from league_season import CHAMPIONS_LEAGUE_LABEL


def _fresh():
    path = tempfile.mktemp(suffix=".db")
    os.environ["DATABASE_PATH"] = path
    import config
    import database as db

    importlib.reload(config)
    importlib.reload(db)
    db.init_db()
    return db


def test_dec1_shows_rm_barca_liga_hides_far_ucl():
    """Tue 1 Dec evening: Liga + PL midweek open; no UCL this week."""
    db = _fresh()
    db.seed_league_season_matches()
    now = datetime(2026, 12, 1, 21, 0, 0)
    matches = db.list_next_open_match_per_league_club(now=now)
    pairs = {(m.home_team, m.away_team) for m in matches}
    assert ("ريال سوسيداد", "ريال مدريد") in pairs
    assert ("برشلونة", "أتلتيكو مدريد") in pairs
    assert ("تشيلسي", "كريستال بالاس") in pairs
    assert ("ليفربول", "ساندرلاند") in pairs
    assert ("مانشستر سيتي", "ليدز يونايتد") in pairs
    assert ("برنتفورد", "أرسنال") in pairs
    assert ("نيوكاسل", "مانشستر يونايتد") in pairs
    ucl = [m for m in matches if CHAMPIONS_LEAGUE_LABEL in (m.kickoff_at or "")]
    assert ucl == [], f"UCL must wait for 72h, got: {[(m.home_team, m.away_team) for m in ucl]}"
    assert ("برشلونة", "مانشستر سيتي") not in pairs
    assert ("مانشستر يونايتد", "لايبزيغ") not in pairs
    assert ("أرسنال", "ريال مدريد") not in pairs
    # Wrong legacy Chelsea–Liverpool slot must not replace tonight's Palace game.
    assert ("تشيلسي", "ليفربول") not in pairs


def test_far_ucl_next_match_does_not_accept_predictions():
    db = _fresh()
    db.seed_league_season_matches()
    now = datetime(2026, 12, 1, 21, 0, 0)
    ucl = next(
        m
        for m in db.list_matches(open_only=False, limit=None)
        if m.home_team == "أرسنال"
        and m.away_team == "ريال مدريد"
        and CHAMPIONS_LEAGUE_LABEL in (m.kickoff_at or "")
    )
    # Domestic Brentford is next for Arsenal; UCL stays blocked either way.
    assert not db.match_is_next_for_tracked_club(ucl, now=now)
    assert not db.match_in_prediction_window(ucl, now=now)
    assert not db.match_accepts_predictions(ucl, now=now)


def test_ucl_opens_inside_72h_window():
    db = _fresh()
    db.seed_league_season_matches()
    # Sat 6 Dec — Mon UCL (Barça/MU) is inside 72h; Tue Arsenal–Madrid still outside.
    now = datetime(2026, 12, 6, 10, 0, 0)
    matches = db.list_next_open_match_per_league_club(now=now)
    pairs = {(m.home_team, m.away_team) for m in matches}
    assert ("برشلونة", "مانشستر سيتي") in pairs
    assert ("مانشستر يونايتد", "لايبزيغ") in pairs
    assert ("أرسنال", "ريال مدريد") not in pairs
    for match in matches:
        if CHAMPIONS_LEAGUE_LABEL in (match.kickoff_at or ""):
            assert db.match_in_prediction_window(match, now=now)
            assert db.match_accepts_predictions(match, now=now)

    # Sun 7 Dec — Tue UCL (Arsenal–Madrid, Liverpool–Porto) enters the window.
    later = datetime(2026, 12, 7, 0, 0, 0)
    later_pairs = {
        (m.home_team, m.away_team)
        for m in db.list_next_open_match_per_league_club(now=later)
    }
    assert ("أرسنال", "ريال مدريد") in later_pairs
    assert ("ليفربول", "بورتو") in later_pairs

"""This weekend's fixtures must appear in the bot match list."""

import importlib
import os
import tempfile
from datetime import datetime


def _fresh_db():
    path = tempfile.mktemp(suffix=".db")
    os.environ["DATABASE_PATH"] = path
    import config
    import database as db

    importlib.reload(config)
    importlib.reload(db)
    db.init_db()
    return db


def test_list_next_open_shows_dec_19_21_weekend():
    db = _fresh_db()
    db.seed_league_season_matches()
    # Saturday morning Baghdad / early UTC on match day.
    now = datetime(2026, 12, 19, 4, 0, 0)
    matches = db.list_next_open_match_per_league_club(now=now)
    pairs = {(m.home_team, m.away_team) for m in matches}
    assert ("مانشستر سيتي", "هال") in pairs
    assert ("ليفربول", "توتنهام") in pairs
    assert ("برشلونة", "ريال سوسيداد") in pairs
    assert ("أرسنال", "مانشستر يونايتد") in pairs
    assert ("ديبورتيفو", "ريال مدريد") in pairs
    assert ("تشيلسي", "أستون فيلا") in pairs
    for match in matches:
        assert db.match_accepts_predictions(match, now=now)

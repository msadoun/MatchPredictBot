"""Duplicate same-day fixtures must all receive the ESPN final score."""

import importlib
import os
import tempfile
from datetime import datetime
from unittest.mock import patch


def _fresh():
    path = tempfile.mktemp(suffix=".db")
    os.environ["DATABASE_PATH"] = path
    import config
    import database as db
    import results_sync as rs

    importlib.reload(config)
    importlib.reload(db)
    db.init_db()
    importlib.reload(rs)
    return db, rs


def test_find_match_ids_returns_all_same_day_duplicates():
    db, rs = _fresh()
    now = datetime.utcnow().isoformat()
    with db.get_db() as conn:
        conn.execute(
            "INSERT INTO matches (home_team, away_team, kickoff_at, is_open, created_at) "
            "VALUES (?,?,?,?,?)",
            (
                "تشيلسي",
                "ليفربول",
                "2026-12-05T12:30:00 · الجولة 14 · الدوري الإنجليزي",
                0,
                now,
            ),
        )
        conn.execute(
            "INSERT INTO matches (home_team, away_team, kickoff_at, is_open, created_at) "
            "VALUES (?,?,?,?,?)",
            (
                "تشيلسي",
                "ليفربول",
                "2026-12-05T15:00:00 · الجولة 14 · الدوري الإنجليزي",
                0,
                now,
            ),
        )

    ids = rs._find_match_ids("تشيلسي", "ليفربول", "2026-12-05")
    assert ids == [1, 2]


def test_espn_result_stores_on_duplicate_with_predictions():
    """Predictions on a non-primary duplicate must get the actual score."""
    db, rs = _fresh()
    now = datetime.utcnow().isoformat()
    with db.get_db() as conn:
        conn.execute(
            "INSERT INTO matches (home_team, away_team, kickoff_at, is_open, created_at) "
            "VALUES (?,?,?,?,?)",
            (
                "تشيلسي",
                "ليفربول",
                "2026-12-05T12:30:00 · الجولة 14 · الدوري الإنجليزي",
                0,
                now,
            ),
        )
        conn.execute(
            "INSERT INTO matches (home_team, away_team, kickoff_at, is_open, created_at) "
            "VALUES (?,?,?,?,?)",
            (
                "تشيلسي",
                "ليفربول",
                "2026-12-05T15:00:00 · الجولة 14 · الدوري الإنجليزي",
                0,
                now,
            ),
        )

    user = db.upsert_user(42, "fan", "Fan")
    # User predicted on the duplicate (id=2), not the primary.
    db.save_prediction(user.id, 2, 2, 1, allow_closed=True)

    fake = {
        "date": "2026-12-05",
        "home_ar": "تشيلسي",
        "away_ar": "ليفربول",
        "home_score": 3,
        "away_score": 0,
        "league": "eng.1",
    }
    with patch.object(rs, "_iter_scoreboard_results", return_value=[fake]):
        assert rs.restore_match_result_from_espn(2)

    primary = db.get_match(1)
    duplicate = db.get_match(2)
    assert primary.home_score == 3 and primary.away_score == 0
    assert duplicate.home_score == 3 and duplicate.away_score == 0
    prediction = db.get_user_prediction(user.id, 2)
    assert prediction.points == 1  # correct winner, wrong goals


def test_sync_match_results_updates_all_duplicates():
    db, rs = _fresh()
    now = datetime.utcnow().isoformat()
    with db.get_db() as conn:
        conn.execute(
            "INSERT INTO matches (home_team, away_team, kickoff_at, is_open, created_at) "
            "VALUES (?,?,?,?,?)",
            (
                "مانشستر يونايتد",
                "كونتري",
                "2026-12-05T15:00:00 · الجولة 14 · الدوري الإنجليزي",
                0,
                now,
            ),
        )
        conn.execute(
            "INSERT INTO matches (home_team, away_team, kickoff_at, is_open, created_at) "
            "VALUES (?,?,?,?,?)",
            (
                "مانشستر يونايتد",
                "كونتري",
                "2026-12-05T16:35:00 · الجولة 14 · الدوري الإنجليزي",
                0,
                now,
            ),
        )

    fake = {
        "date": "2026-12-05",
        "home_ar": "مانشستر يونايتد",
        "away_ar": "كونتري",
        "home_score": 3,
        "away_score": 1,
        "league": "eng.1",
    }
    with patch.object(rs, "_iter_scoreboard_results", return_value=[fake]):
        stats = rs.sync_match_results_from_espn(days_back=0, days_ahead=0)

    assert stats["updated"] == 2
    assert db.get_match(1).home_score == 3
    assert db.get_match(2).away_score == 1


def test_seed_merges_duplicate_fixtures_onto_scored_primary():
    db, _ = _fresh()
    now = datetime.utcnow().isoformat()
    with db.get_db() as conn:
        conn.execute(
            "INSERT INTO matches (home_team, away_team, kickoff_at, is_open, "
            "home_score, away_score, created_at) VALUES (?,?,?,?,?,?,?)",
            (
                "تشيلسي",
                "ليفربول",
                "2026-12-05T12:30:00 · الجولة 14 · الدوري الإنجليزي",
                0,
                3,
                0,
                now,
            ),
        )
        conn.execute(
            "INSERT INTO matches (home_team, away_team, kickoff_at, is_open, created_at) "
            "VALUES (?,?,?,?,?)",
            (
                "تشيلسي",
                "ليفربول",
                "2026-12-05T15:00:00 · الجولة 14 · الدوري الإنجليزي",
                0,
                now,
            ),
        )

    user = db.upsert_user(7, "dup", "Dup")
    db.save_prediction(user.id, 2, 1, 0, allow_closed=True)

    db.seed_league_season_matches()

    chelsea_liverpool = [
        m
        for m in db.list_matches(open_only=False, limit=None)
        if m.home_team == "تشيلسي" and m.away_team == "ليفربول"
    ]
    assert len(chelsea_liverpool) == 1
    match = chelsea_liverpool[0]
    assert match.home_score == 3 and match.away_score == 0
    prediction = db.get_user_prediction(user.id, match.id)
    assert prediction is not None
    assert prediction.home_score == 1 and prediction.away_score == 0


def test_celta_de_vigo_maps_to_arabic():
    _, rs = _fresh()
    assert rs._english_to_arabic("Celta de Vigo") == "سيلتا"
    assert rs._english_to_arabic("RC Celta de Vigo") == "سيلتا"


def test_restore_works_when_kickoff_has_no_league_label():
    """Older rows may store only the ISO kickoff — still import PL/La Liga FT."""
    db, rs = _fresh()
    match = db.add_match(
        "تشيلسي",
        "ليفربول",
        "2026-12-05T12:30:00",
    )
    assert rs._scoreboard_leagues_for_match(
        match.kickoff_at,
        home_team=match.home_team,
        away_team=match.away_team,
    ) == ["esp.1", "eng.1", "uefa.champions"]

    fake = {
        "date": "2026-12-05",
        "home_ar": "تشيلسي",
        "away_ar": "ليفربول",
        "home_score": 3,
        "away_score": 0,
        "league": "eng.1",
    }
    with patch.object(rs, "_iter_scoreboard_results", return_value=[fake]):
        assert rs.restore_match_result_from_espn(match.id)

    updated = db.get_match(match.id)
    assert updated.home_score == 3 and updated.away_score == 0


def test_find_match_ids_includes_near_date_unscored_rows():
    db, rs = _fresh()
    now = datetime.utcnow().isoformat()
    with db.get_db() as conn:
        # Finished older same fixture (should not block attaching FT to today's row)
        conn.execute(
            "INSERT INTO matches (home_team, away_team, kickoff_at, is_open, "
            "home_score, away_score, created_at) VALUES (?,?,?,?,?,?,?)",
            (
                "تشيلسي",
                "ليفربول",
                "2025-12-05T12:30:00 · الجولة 14 · الدوري الإنجليزي",
                0,
                1,
                1,
                now,
            ),
        )
        conn.execute(
            "INSERT INTO matches (home_team, away_team, kickoff_at, is_open, created_at) "
            "VALUES (?,?,?,?,?)",
            (
                "تشيلسي",
                "ليفربول",
                "2026-12-05T12:30:00 · الجولة 14 · الدوري الإنجليزي",
                0,
                now,
            ),
        )

    ids = rs._find_match_ids("تشيلسي", "ليفربول", "2026-12-05")
    assert 2 in ids

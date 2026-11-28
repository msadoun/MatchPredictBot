"""Finished matches must always get prediction points; ESPN names must map."""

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


def test_sabah_fk_maps_to_arabic():
    _, rs = _fresh()
    assert rs._english_to_arabic("Sabah FK") == "صباح"
    assert rs._english_to_arabic("Sabah FC") == "صباح"
    assert rs._english_to_arabic("AS Roma") == "آس روما"


def test_espn_imports_sabah_barcelona_and_scores():
    db, rs = _fresh()
    user = db.upsert_user(501, "fan", "Fan")
    match = db.add_match(
        "صباح",
        "برشلونة",
        "2026-11-25T17:45:00 · الجولة 5 · دوري أبطال أوروبا",
    )
    db.save_prediction(user.id, match.id, 1, 4, allow_closed=True)

    fake = {
        "date": "2026-11-25",
        "home_ar": rs._english_to_arabic("Sabah FK"),
        "away_ar": rs._english_to_arabic("Barcelona"),
        "home_score": 1,
        "away_score": 4,
        "league": "uefa.champions",
    }
    assert fake["home_ar"] == "صباح"
    assert rs._find_match_id(fake["home_ar"], fake["away_ar"], "2026-11-25") == match.id

    with patch.object(rs, "_iter_scoreboard_results", return_value=[fake]):
        assert rs.restore_match_result_from_espn(match.id)

    updated = db.get_match(match.id)
    assert updated.home_score == 1
    assert updated.away_score == 4
    prediction = db.get_user_prediction(user.id, match.id)
    assert prediction.points == 3


def test_set_result_scores_all_predictions_on_match():
    db, _ = _fresh()
    a = db.upsert_user(1, "a", "A")
    b = db.upsert_user(2, "b", "B")
    match = db.add_match(
        "صباح",
        "برشلونة",
        "2026-11-25T17:45:00 · الجولة 5 · دوري أبطال أوروبا",
    )
    db.save_prediction(a.id, match.id, 0, 2, allow_closed=True)
    db.save_prediction(b.id, match.id, 1, 1, allow_closed=True)

    updated = db.set_match_result(match.id, 1, 4)
    assert getattr(updated, "_predictions_scored", 0) == 2
    assert db.get_user_prediction(a.id, match.id).points == 1  # correct winner
    assert db.get_user_prediction(b.id, match.id).points == 0
    assert db.count_unscored_finished_predictions() == 0


def test_sync_heals_null_points_on_finished_match():
    db, _ = _fresh()
    user = db.upsert_user(9, "u", "U")
    match = db.add_match(
        "صباح",
        "برشلونة",
        "2026-11-25T17:45:00 · الجولة 5 · دوري أبطال أوروبا",
    )
    db.save_prediction(user.id, match.id, 1, 4, allow_closed=True)
    # Simulate a result row with unscored predictions (legacy bug).
    with db.get_db() as conn:
        conn.execute(
            "UPDATE matches SET home_score = 1, away_score = 4, is_open = 0 WHERE id = ?",
            (match.id,),
        )
        conn.execute(
            "UPDATE predictions SET points = NULL WHERE match_id = ?",
            (match.id,),
        )
    assert db.count_unscored_finished_predictions() == 1

    with patch(
        "results_sync.import_results_for_finished_matches", return_value=0
    ), patch(
        "results_sync.sync_match_results_from_espn",
        return_value={"updated": 0, "scanned": 0, "skipped": 0, "rescored": 0},
    ), patch(
        "results_sync.restore_missing_override_results", return_value=0
    ), patch(
        "results_sync.clear_scoreboard_cache"
    ):
        stats = db.sync_live_match_scores(full_scan=False)

    assert stats["predictions_unscored"] == 0
    assert db.get_user_prediction(user.id, match.id).points == 3


def test_club_day_fallback_when_opponent_unmapped():
    db, rs = _fresh()
    match = db.add_match(
        "صباح",
        "برشلونة",
        "2026-11-25T17:45:00 · الجولة 5 · دوري أبطال أوروبا",
    )
    # Opponent still Latin (unmapped); Barcelona is tracked → sole club fixture that day.
    assert rs._find_match_id("Unknown FC", "برشلونة", "2026-11-25") == match.id

"""Auto-post user predictions to the group when a match kicks off."""

import asyncio
import importlib
import os
import tempfile
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch


def _fresh():
    path = tempfile.mktemp(suffix=".db")
    os.environ["DATABASE_PATH"] = path
    import config
    import database as db
    import handlers
    import prediction_reports as reports

    importlib.reload(config)
    importlib.reload(db)
    db.init_db()
    importlib.reload(handlers)
    importlib.reload(reports)
    return db, handlers, reports


def test_lists_only_recently_started_matches_with_predictions():
    db, _, _ = _fresh()
    now = datetime(2026, 12, 5, 18, 0, 0)
    started = (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S")
    future = (now + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S")
    # Outside the 24h catch-up lookback — must not post on catch-up.
    old = (now - timedelta(hours=30)).strftime("%Y-%m-%dT%H:%M:%S")

    due = db.add_match("تشيلسي", "ليفربول", f"{started} · الجولة 14 · الدوري الإنجليزي")
    no_preds = db.add_match("أرسنال", "بورنموث", f"{started} · الجولة 15 · الدوري الإنجليزي")
    db.add_match("برشلونة", "سيلتا", f"{future} · الجولة 15 · الدوري الإسباني")
    stale = db.add_match("ريال مدريد", "أوساسونا", f"{old} · الجولة 16 · الدوري الإسباني")

    user = db.upsert_user(111, "alice", "Alice")
    db.save_prediction(user.id, due.id, 2, 1, allow_closed=True)
    db.save_prediction(user.id, stale.id, 1, 0, allow_closed=True)

    ready = db.list_matches_ready_for_kickoff_prediction_post(now=now)
    ids = {m.id for m in ready}
    assert due.id in ids
    assert no_preds.id not in ids
    assert stale.id not in ids


def test_mark_posted_prevents_duplicate_listing():
    db, _, _ = _fresh()
    now = datetime(2026, 12, 5, 18, 0, 0)
    started = (now - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S")
    match = db.add_match("مانشستر سيتي", "تشيلسي", f"{started} · الجولة 15 · الدوري الإنجليزي")
    user = db.upsert_user(222, "bob", "Bob")
    db.save_prediction(user.id, match.id, 3, 1, allow_closed=True)

    assert db.list_matches_ready_for_kickoff_prediction_post(now=now)
    db.mark_kickoff_predictions_posted(match.id)
    assert db.kickoff_predictions_posted(match.id)
    assert db.list_matches_ready_for_kickoff_prediction_post(now=now) == []


def test_kickoff_message_lists_user_predictions():
    db, handlers, reports = _fresh()
    future = (datetime.utcnow() + timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%S")
    match = db.add_match(
        "برنتفورد",
        "أرسنال",
        f"{future} · الجولة 13 · الدوري الإنجليزي",
    )
    alice = db.upsert_user(1, "a", "أحمد")
    bob = db.upsert_user(2, "b", "باسم")
    db.save_prediction(alice.id, match.id, 1, 2)
    db.save_prediction(bob.id, match.id, 0, 3)
    with db.get_db() as conn:
        conn.execute(
            "UPDATE predictions SET is_doubled = 1 WHERE user_id = ? AND match_id = ?",
            (bob.id, match.id),
        )

    text = handlers.build_kickoff_predictions_text(match)
    assert "بدأت المباراة" in text
    assert "برنتفورد" in text
    assert "أرسنال" in text
    assert "أحمد" in text
    assert "باسم" in text
    assert "1-2" in text or "برنتفورد 1-2 أرسنال" in text
    assert "X2" in text
    assert reports.format_kickoff_predictions_message(match).startswith("⚽")


def test_send_kickoff_predictions_to_group_posts_once():
    db, handlers, _ = _fresh()
    now = datetime.utcnow()
    started = (now - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%S")
    match = db.add_match("ليفربول", "ساندرلاند", f"{started} · الجولة 13 · الدوري الإنجليزي")
    user = db.upsert_user(9, "c", "خالد")
    db.save_prediction(user.id, match.id, 2, 0, allow_closed=True)

    bot = AsyncMock()
    with patch.object(handlers, "_resolve_remind_group_chat_id", return_value=-100999):
        result = asyncio.get_event_loop().run_until_complete(
            handlers.send_kickoff_predictions_to_group(bot, match)
        )
        again = asyncio.get_event_loop().run_until_complete(
            handlers.send_kickoff_predictions_to_group(bot, match)
        )

    assert result == "sent"
    assert again == "already"
    bot.send_message.assert_awaited_once()
    kwargs = bot.send_message.await_args.kwargs
    assert kwargs["chat_id"] == -100999
    assert "بدأت المباراة" in kwargs["text"]
    assert "خالد" in kwargs["text"]
    assert db.kickoff_predictions_posted(match.id)


def test_post_due_kickoff_predictions_sends_ready_matches():
    db, handlers, _ = _fresh()
    now = datetime.utcnow()
    started = (now - timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M:%S")
    match = db.add_match("نيوكاسل", "مانشستر يونايتد", f"{started} · الجولة 13 · الدوري الإنجليزي")
    user = db.upsert_user(7, "d", "دانا")
    db.save_prediction(user.id, match.id, 1, 1, allow_closed=True)

    bot = AsyncMock()
    with patch.object(handlers, "_resolve_remind_group_chat_id", return_value=-1001):
        sent = asyncio.get_event_loop().run_until_complete(
            handlers.post_due_kickoff_predictions(bot)
        )
        sent_again = asyncio.get_event_loop().run_until_complete(
            handlers.post_due_kickoff_predictions(bot)
        )

    assert sent == 1
    assert sent_again == 0
    assert bot.send_message.await_count == 1


def test_kickoff_post_does_not_change_scores_or_points():
    """Group announcement must not touch results or leaderboard points."""
    db, handlers, _ = _fresh()
    now = datetime.utcnow()
    started = (now - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S")
    match = db.add_match("تشيلسي", "ليفربول", f"{started} · الجولة 14 · الدوري الإنجليزي")
    user = db.upsert_user(3, "e", "إياد")
    db.save_prediction(user.id, match.id, 2, 0, allow_closed=True)

    before = db.get_match(match.id)
    before_pred = db.get_user_prediction(user.id, match.id)
    bot = AsyncMock()
    with patch.object(handlers, "_resolve_remind_group_chat_id", return_value=-42):
        result = asyncio.get_event_loop().run_until_complete(
            handlers.send_kickoff_predictions_to_group(bot, match)
        )

    assert result == "sent"
    after = db.get_match(match.id)
    after_pred = db.get_user_prediction(user.id, match.id)
    assert after.home_score is None and after.away_score is None
    assert before.home_score == after.home_score
    assert before.away_score == after.away_score
    assert after_pred.points is None
    assert before_pred.points == after_pred.points
    assert before_pred.home_score == after_pred.home_score
    assert before_pred.away_score == after_pred.away_score

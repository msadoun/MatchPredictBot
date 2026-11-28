"""Admin group predict reminder builds open-match text."""

import importlib
import os
import tempfile
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch


def _fresh():
    path = tempfile.mktemp(suffix=".db")
    os.environ["DATABASE_PATH"] = path
    import config
    import database as db
    import handlers

    importlib.reload(config)
    importlib.reload(db)
    db.init_db()
    importlib.reload(handlers)
    return db, handlers


def test_build_predict_reminder_lists_open_matches():
    db, handlers = _fresh()
    soon = (datetime.utcnow() + timedelta(hours=12)).strftime("%Y-%m-%dT%H:%M:%S")
    match = db.add_match(
        "صباح",
        "برشلونة",
        f"{soon} · الجولة 5 · دوري أبطال أوروبا",
    )
    # Force open acceptance for the reminder list.
    with patch.object(db, "list_next_open_match_per_league_club", return_value=[match]), patch.object(
        db, "match_accepts_predictions", return_value=True
    ):
        text = handlers.build_predict_reminder_text()
        with_note = handlers.build_predict_reminder_text("الفرصة الآن")
    assert "⏰ توقع:" in text
    assert "صباح" in text
    assert "برشلونة" in text
    assert soon in text
    assert f"#{match.id}" not in text
    assert "يا جماعة" not in text
    assert "الفرصة الآن" in with_note
    assert "صباح" in with_note


def test_build_predict_reminder_when_no_open_matches():
    _, handlers = _fresh()
    with patch.object(handlers.db, "list_next_open_match_per_league_club", return_value=[]):
        text = handlers.build_predict_reminder_text()
    assert text == "لا توجد مباريات مفتوحة للتوقع حالياً."


def test_resolve_remind_group_uses_env(monkeypatch):
    _, handlers = _fresh()
    monkeypatch.setattr(handlers, "ALKORAM3NA_GROUP_CHAT_ID", "-100123")
    assert handlers._resolve_remind_group_chat_id() == -100123

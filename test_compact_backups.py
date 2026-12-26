import asyncio
import gzip
import importlib
import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest


def run_async(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()
        asyncio.set_event_loop(asyncio.new_event_loop())


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "bot.db"))
    import config
    import database
    import prediction_backup
    import prediction_persistence
    import backup_delivery
    import remote_prediction_backup
    import telegram_backup

    modules = [
        config,
        database,
        prediction_backup,
        prediction_persistence,
        backup_delivery,
        remote_prediction_backup,
        telegram_backup,
    ]
    for module in modules:
        importlib.reload(module)
    monkeypatch.setattr(remote_prediction_backup, "REMOTE_PREDICTION_BACKUP_URL", "")
    database.init_db()

    user = database.upsert_user(100, "fan", "مشجع")
    matches = []
    with database.get_db() as conn:
        for i in range(4):
            cur = conn.execute(
                "INSERT INTO matches (home_team, away_team, kickoff_at, is_open, created_at) "
                "VALUES (?,?,?,?,?)",
                ("تشيلسي", "ليفربول", "2026-12-27T12:30:00", 1, datetime.utcnow().isoformat()),
            )
            matches.append(cur.lastrowid)

    def save(index, home=1):
        database.save_prediction(user.id, matches[index], home, 0, allow_closed=True)

    yield SimpleNamespace(
        db=database,
        pb=prediction_backup,
        pp=prediction_persistence,
        delivery=backup_delivery,
        remote=remote_prediction_backup,
        telegram=telegram_backup,
        save=save,
        user=user,
        matches=matches,
        path=tmp_path,
    )


def _legacy(env, day, predictions):
    env.pb.BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    path = env.pb.BACKUPS_DIR / f"predictions_202612{day:02d}_120000.json"
    path.write_text(
        json.dumps(
            {"saved_at": "2026-12-01", "count": len(predictions), "predictions": predictions},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return path


def test_startup_consolidates_legacy_backups_without_losing_predictions(env):
    for i in range(3):
        env.save(i)
    predictions = env.pb.export_predictions_payload()["predictions"]
    for day in range(1, 11):
        _legacy(env, day, predictions[:2])
    _legacy(env, 11, [predictions[2]])
    corrupt = env.pb.BACKUPS_DIR / "predictions_20261212_120000.json"
    corrupt.write_text("{broken", encoding="utf-8")

    with env.db.get_db() as conn:
        conn.execute("DELETE FROM predictions")

    result = env.pp.run_startup_persistence()
    assert result["count"] == 3
    files = env.pb.list_backup_paths()
    compressed = [p for p in files if p.name.endswith(".json.gz")]
    assert len(compressed) == 1
    assert corrupt.exists()
    assert not [p for p in files if p.name.endswith(".json") and p != corrupt]

    restored = env.pb.read_backup_payload(compressed[0])["predictions"]
    assert {p["match_id"] for p in restored} == set(env.matches[:3])
    assert json.loads(gzip.decompress(compressed[0].read_bytes()))["count"] == 3


def test_unchanged_backups_are_reused_and_retention_is_bounded(env):
    env.save(0)
    first = env.pb.backup_predictions()
    original = first.read_bytes()
    assert env.pb.backup_predictions(force=True) == first
    env.db.init_db()
    assert env.pb.list_backup_paths() == [first]
    assert first.read_bytes() == original

    for home in range(2, 7):
        env.save(0, home=home)
        latest = env.pb.backup_predictions()
    assert len(env.pb.list_backup_paths()) == 2
    assert env.pb.read_backup_payload(latest)["predictions"][0]["home_score"] == 6

    with env.db.get_db() as conn:
        conn.execute("DELETE FROM predictions")
    assert env.pb.restore_predictions_from_file(latest) == (1, 0)
    assert env.db.get_user_prediction(env.user.id, env.matches[0]).home_score == 6


def test_failed_write_keeps_existing_backups(env, monkeypatch):
    env.save(0)
    predictions = env.pb.export_predictions_payload()["predictions"]
    legacy = _legacy(env, 1, predictions)

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(env.pb, "atomic_write_bytes", fail)
    with pytest.raises(OSError):
        env.pb.backup_predictions()
    assert legacy.exists()


def test_empty_database_still_compacts_backups_and_restores_legacy_json(env):
    env.save(0)
    predictions = env.pb.export_predictions_payload()["predictions"]
    _legacy(env, 1, predictions)
    _legacy(env, 2, predictions)
    with env.db.get_db() as conn:
        conn.execute("DELETE FROM predictions")

    path = env.pb.compact_existing_backups()
    assert env.pb.list_backup_paths() == [path]
    legacy = _legacy(env, 3, predictions)
    assert env.pb.restore_predictions_from_file(legacy) == (1, 0)


def test_archive_and_database_backups_are_reduced(env):
    env.save(0)
    line = env.pp.ARCHIVE_PATH.read_text(encoding="utf-8")
    with env.pp.ARCHIVE_PATH.open("a", encoding="utf-8") as handle:
        handle.write(line * 20)
    env.pp.compact_prediction_archive()
    assert len(env.pp.ARCHIVE_PATH.read_text(encoding="utf-8").splitlines()) == 1

    env.save(0)
    assert len(env.pp.ARCHIVE_PATH.read_text(encoding="utf-8").splitlines()) == 1
    env.save(0, home=2)
    assert len(env.pp.ARCHIVE_PATH.read_text(encoding="utf-8").splitlines()) == 2
    env.pp.compact_prediction_archive()
    archived = json.loads(env.pp.ARCHIVE_PATH.read_text(encoding="utf-8"))
    assert archived["home_score"] == 2

    first = env.pp.backup_database_file()
    assert env.pp.backup_database_file() == first
    for home in range(3, 11):
        env.save(0, home=home)
        env.pp.backup_database_file()
    assert len(list(env.pp.DB_BACKUPS_DIR.glob("bot_*.db"))) == 5

    with env.db.get_db() as conn:
        conn.execute("DELETE FROM predictions")
    assert env.pp.restore_from_archive() == 1
    assert env.db.get_user_prediction(env.user.id, env.matches[0]).home_score == 10


def test_external_backups_are_sent_only_when_content_changes(env, monkeypatch):
    env.save(0)
    monkeypatch.setattr(env.telegram, "ADMIN_USER_IDS", {1, 2})
    bot = SimpleNamespace(send_document=AsyncMock())

    assert run_async(env.telegram.send_backup_to_admins(bot))
    assert bot.send_document.await_count == 2
    document = bot.send_document.await_args.kwargs["document"]
    assert document.name.endswith(".json.gz")
    assert json.loads(gzip.decompress(document.getvalue()))["count"] == 1

    importlib.reload(env.delivery)
    assert not run_async(env.telegram.send_backup_to_admins(bot))
    assert bot.send_document.await_count == 2

    post = Mock(return_value=Mock())
    monkeypatch.setattr(env.remote, "REMOTE_PREDICTION_BACKUP_URL", "https://example.invalid/backup")
    monkeypatch.setattr(env.remote.httpx, "post", post)
    assert env.remote.push_remote_backup()
    assert not env.remote.push_remote_backup()
    assert post.call_count == 1
    sent = json.loads(post.call_args.kwargs["content"])
    assert sent["count"] == 1

    env.save(0, home=3)
    assert post.call_count == 2
    assert run_async(env.telegram.send_backup_to_admins(bot))
    assert bot.send_document.await_count == 4

    path = env.pb.backup_predictions()
    env.save(1)
    env.save(2)
    path = env.pb.backup_predictions()
    with env.db.get_db() as conn:
        conn.execute("DELETE FROM predictions")
    post.reset_mock()
    assert env.pb.restore_predictions_from_file(path) == (3, 0)
    assert post.call_count == 1


def test_failed_telegram_delivery_retries_only_failed_admin(env, monkeypatch):
    env.save(0)
    monkeypatch.setattr(env.telegram, "ADMIN_USER_IDS", {1, 2})
    calls = []

    async def send_document(**kwargs):
        calls.append(kwargs["chat_id"])
        if kwargs["chat_id"] == 2 and calls.count(2) == 1:
            raise RuntimeError("temporary failure")

    bot = SimpleNamespace(send_document=send_document)
    assert run_async(env.telegram.send_backup_to_admins(bot))
    assert run_async(env.telegram.send_backup_to_admins(bot))
    assert calls.count(1) == 1
    assert calls.count(2) == 2

import functools
import gzip
import json
import logging
import os
import re
import sqlite3
import tempfile
import threading
import zlib
from datetime import datetime, timedelta
from pathlib import Path

from config import DATABASE_PATH

logger = logging.getLogger(__name__)

BACKUPS_DIR = DATABASE_PATH.parent / "backups"
MAX_BACKUPS = 2

_lock = threading.RLock()
_cache_signature = None
_cache_entries = None
_NAME_RE = re.compile(r"^predictions_(\d{8}_\d{6})(?:_(\d{6}))?\.json(?:\.gz)?$")


def _synchronized(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _lock:
            return fn(*args, **kwargs)

    return wrapper


def compact_json(payload) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".backup-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def read_backup_payload(path: Path) -> dict:
    """Read both compressed backups and legacy uncompressed JSON backups."""
    raw = path.read_bytes()
    if raw.startswith(b"\x1f\x8b"):
        try:
            raw = gzip.decompress(raw)
        except (OSError, EOFError, zlib.error) as exc:
            raise ValueError(f"Invalid compressed backup: {path.name}") from exc
    return json.loads(raw.decode("utf-8"))


def _timestamp(path: Path) -> datetime | None:
    match = _NAME_RE.match(path.name)
    if not match:
        return None
    try:
        value = datetime.strptime(match.group(1), "%Y%m%d_%H%M%S")
        return value.replace(microsecond=int(match.group(2) or 0))
    except ValueError:
        return None


def _backup_path(stamp: str | None = None) -> Path:
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    if stamp is None:
        stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S_%f")
    return BACKUPS_DIR / f"predictions_{stamp}.json.gz"


def _new_backup_path() -> Path:
    now = datetime.utcnow()
    timestamps = [ts for path in list_backup_paths() if (ts := _timestamp(path)) is not None]
    if timestamps:
        latest = max(timestamps)
        if now <= latest:
            now = latest + timedelta(microseconds=1)
    return _backup_path(now.strftime("%Y%m%d_%H%M%S_%f"))


def count_predictions() -> int:
    from database import get_db

    try:
        with get_db() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM predictions").fetchone()[0])
    except sqlite3.OperationalError:
        return 0


def export_predictions_payload() -> dict:
    from database import get_db

    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT
                u.telegram_id,
                u.username,
                u.display_name,
                p.match_id,
                p.home_score,
                p.away_score,
                p.points,
                p.created_at,
                p.updated_at
            FROM predictions p
            INNER JOIN users u ON u.id = p.user_id
            ORDER BY p.id ASC
            """
        ).fetchall()

    return {
        "saved_at": datetime.utcnow().isoformat(),
        "count": len(rows),
        "predictions": [
            {
                "telegram_id": row["telegram_id"],
                "username": row["username"],
                "display_name": row["display_name"],
                "match_id": row["match_id"],
                "home_score": row["home_score"],
                "away_score": row["away_score"],
                "points": row["points"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        ],
    }


def _prediction_key(item: dict) -> tuple[int, int]:
    if not isinstance(item, dict):
        raise ValueError("Invalid prediction record")
    try:
        int(item["home_score"])
        int(item["away_score"])
        return int(item["telegram_id"]), int(item["match_id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Invalid prediction record") from exc


def _validated_predictions(payload) -> list[dict]:
    if not isinstance(payload, dict):
        raise ValueError("Invalid backup payload")
    items = payload.get("predictions")
    if items is None:
        items = []
    if not isinstance(items, list):
        raise ValueError("Invalid backup predictions")
    for item in items:
        _prediction_key(item)
    return items


def _read_backup_count(path: Path) -> int:
    try:
        payload = read_backup_payload(path)
        return len(_validated_predictions(payload))
    except (OSError, ValueError):
        return 0


def list_backup_paths() -> list[Path]:
    if not BACKUPS_DIR.is_dir():
        return []
    files = list(BACKUPS_DIR.glob("predictions_*.json"))
    files.extend(BACKUPS_DIR.glob("predictions_*.json.gz"))
    return sorted(
        files,
        key=lambda path: (_timestamp(path) or datetime.min, path.name.endswith(".gz"), path.name),
        reverse=True,
    )


def latest_backup_path() -> Path | None:
    files = list_backup_paths()
    return files[0] if files else None


@_synchronized
def _load_backups(*, strict: bool = False) -> list[tuple[Path, list[dict] | None]]:
    """Load backups newest first, reusing parsed data while files are unchanged."""
    global _cache_signature, _cache_entries
    paths = list_backup_paths()
    signature = [str(BACKUPS_DIR)]
    try:
        for path in paths:
            st = path.stat()
            signature.append((str(path), st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns))
    except OSError:
        if strict:
            raise
        signature = None

    if signature is not None and signature == _cache_signature and _cache_entries is not None:
        return _cache_entries

    entries: list[tuple[Path, list[dict] | None]] = []
    cacheable = signature is not None
    for path in paths:
        try:
            items = _validated_predictions(read_backup_payload(path))
        except OSError as exc:
            logger.warning("Could not read prediction backup %s: %s", path.name, exc)
            if strict:
                raise
            cacheable = False
            items = None
        except ValueError as exc:
            logger.warning("Keeping unreadable prediction backup %s: %s", path.name, exc)
            items = None
        entries.append((path, items))

    if cacheable:
        _cache_signature = signature
        _cache_entries = entries
    return entries


def _best_entry(entries):
    best = None
    for path, items in entries:
        if items is None:
            continue
        if best is None or len(items) > len(best[1]):
            best = (path, items)
    return best


@_synchronized
def best_backup_path() -> Path | None:
    best = _best_entry(_load_backups())
    return best[0] if best else None


def _merge_predictions(current: list[dict], entries) -> list[dict]:
    # Current database values win. For historical conflicts, prefer the backup
    # that previous versions would have used for recovery.
    merged = list(current)
    seen = {_prediction_key(item) for item in current}
    best = _best_entry(entries)
    ordered = []
    if best is not None:
        ordered.append(best)
        ordered.extend(entry for entry in entries if entry[0] != best[0])
    for _, items in ordered:
        if items is None:
            continue
        for item in items:
            key = _prediction_key(item)
            if key not in seen:
                seen.add(key)
                merged.append(item)
    return merged


def _is_compressed(path: Path) -> bool:
    return path.name.endswith(".json.gz")


@_synchronized
def _write_consolidated_backup(current: list[dict] | None) -> Path | None:
    entries = _load_backups(strict=True)
    valid = [(path, items) for path, items in entries if items is not None]
    if current is None and not valid:
        return None

    merged = _merge_predictions(current or [], entries)
    target = None
    if valid:
        newest_path, newest_items = valid[0]
        if _is_compressed(newest_path) and newest_items == merged:
            target = newest_path

    created = target is None
    if created:
        target = _new_backup_path()
        payload = {
            "saved_at": datetime.utcnow().isoformat(),
            "count": len(merged),
            "predictions": merged,
        }
        atomic_write_bytes(target, gzip.compress(compact_json(payload), compresslevel=6, mtime=0))
        if _validated_predictions(read_backup_payload(target)) != merged:
            raise OSError("Compressed prediction backup verification failed")
        logger.info("Backed up %d predictions to %s", len(merged), target.name)

    keep = {target}
    # Keep one previous compressed copy as a fallback.
    for path, _ in valid:
        if len(keep) >= MAX_BACKUPS:
            break
        if path != target and _is_compressed(path):
            keep.add(path)

    removed = 0
    freed = 0
    for path, _ in valid:
        if path in keep:
            continue
        try:
            size = path.stat().st_size
            path.unlink()
            removed += 1
            freed += size
        except OSError as exc:
            logger.warning("Could not remove old prediction backup %s: %s", path.name, exc)
    if removed:
        logger.info("Removed %d redundant prediction backups (%d bytes)", removed, freed)
    return target


def backup_predictions(*, force: bool = False) -> Path | None:
    count = count_predictions()
    if count == 0:
        return None
    # force is retained for callers; identical backups are always reused.
    payload = export_predictions_payload()
    return _write_consolidated_backup(payload["predictions"])


@_synchronized
def compact_existing_backups() -> Path | None:
    """Consolidate existing backups, including when the database is empty."""
    if BACKUPS_DIR.is_dir():
        for temp in BACKUPS_DIR.glob(".backup-*.tmp"):
            try:
                temp.unlink()
            except OSError as exc:
                logger.warning("Could not remove temporary backup %s: %s", temp.name, exc)
    if count_predictions() > 0:
        return backup_predictions()
    return _write_consolidated_backup(None)


def backup_predictions_if_needed() -> Path | None:
    return backup_predictions()


def backup_before_migrations() -> Path | None:
    """Snapshot predictions before schema migrations — never deletes data."""
    if count_predictions() == 0:
        return None
    return backup_predictions(force=True)


def _batch_restore(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        from remote_prediction_backup import batch_remote_backups

        return batch_remote_backups(fn)(*args, **kwargs)

    return wrapper


@_batch_restore
def restore_predictions_from_file(
    path: Path,
    *,
    only_if_empty: bool = False,
) -> tuple[int, int]:
    """Insert missing predictions only — never overwrite or delete existing rows."""
    from database import get_db, get_user_by_telegram_id, save_prediction, upsert_user

    if only_if_empty and count_predictions() > 0:
        return 0, 0

    payload = read_backup_payload(path)
    items = payload.get("predictions") or []
    restored = 0
    skipped = 0

    for item in items:
        telegram_id = int(item["telegram_id"])
        match_id = int(item["match_id"])
        user = get_user_by_telegram_id(telegram_id)
        if not user:
            user = upsert_user(
                telegram_id,
                item.get("username"),
                item.get("display_name") or str(telegram_id),
            )

        with get_db() as conn:
            existing = conn.execute(
                """
                SELECT 1 FROM predictions
                WHERE user_id = ? AND match_id = ?
                LIMIT 1
                """,
                (user.id, match_id),
            ).fetchone()
        if existing:
            skipped += 1
            continue

        try:
            save_prediction(
                user.id,
                match_id,
                int(item["home_score"]),
                int(item["away_score"]),
                allow_closed=True,
            )
            restored += 1
        except ValueError:
            skipped += 1

    return restored, skipped


def merge_missing_predictions_from_backup() -> int:
    """On startup: fill in any predictions missing from the richest backup."""
    path = best_backup_path()
    if not path:
        return 0
    restored, _ = restore_predictions_from_file(path, only_if_empty=False)
    if restored:
        logger.info("Merged %d missing predictions from %s", restored, path.name)
    return restored


def maybe_auto_restore_predictions() -> int:
    """Legacy alias — merge missing rows, never replace the whole database."""
    return merge_missing_predictions_from_backup()

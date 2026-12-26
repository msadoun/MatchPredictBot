"""Remember which prediction backups were successfully sent off the server."""

import hashlib
import json
import logging
import threading

from config import DATABASE_PATH
from prediction_backup import atomic_write_bytes, compact_json

logger = logging.getLogger(__name__)

STATE_PATH = DATABASE_PATH.parent / "backup_delivery.json"
_lock = threading.RLock()
_cache = None
_memory_fallback: dict[str, str] = {}


def fingerprint(predictions: list[dict]) -> str:
    data = json.dumps(predictions, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _state() -> dict:
    global _cache
    try:
        st = STATE_PATH.stat()
    except FileNotFoundError:
        return {}
    signature = (str(STATE_PATH), st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    if _cache is not None and _cache[0] == signature:
        return dict(_cache[1])
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    _cache = (signature, data)
    return dict(data)


def was_delivered(channel: str, value: str) -> bool:
    with _lock:
        if channel in _memory_fallback:
            return _memory_fallback[channel] == value
        return _state().get(channel) == value


def mark_delivered(channel: str, value: str) -> None:
    with _lock:
        data = _state()
        data.update(_memory_fallback)
        data[channel] = value
        try:
            atomic_write_bytes(STATE_PATH, compact_json(data))
        except OSError as exc:
            logger.warning("Could not save backup delivery state: %s", exc)
            _memory_fallback[channel] = value
            return
        _memory_fallback.clear()


def clear_delivery_state() -> None:
    global _cache
    with _lock:
        _memory_fallback.clear()
        _cache = None
        STATE_PATH.unlink(missing_ok=True)

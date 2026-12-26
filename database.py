import logging
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterator

from config import DATABASE_PATH
from scoring import calculate_points

logger = logging.getLogger(__name__)

# chat_id=0 → one global manual base per user (same total in every group leaderboard)
GLOBAL_MANUAL_POINTS_CHAT_ID = 0


@dataclass
class User:
    id: int
    telegram_id: int
    username: str | None
    display_name: str


@dataclass
class Match:
    id: int
    home_team: str
    away_team: str
    kickoff_at: str | None
    home_score: int | None
    away_score: int | None
    is_open: bool
    predictions_override: bool = False


@dataclass
class Prediction:
    id: int
    user_id: int
    match_id: int
    home_score: int
    away_score: int
    points: int | None
    is_doubled: bool = False


@dataclass
class LeaderboardEntry:
    rank: int
    display_name: str
    username: str | None
    total_points: int
    predictions_count: int
    exact_hits: int
    goal_hits: int
    winner_hits: int


def _prediction_points_sql() -> str:
    return """
        COALESCE((
            SELECT SUM(COALESCE(pp.points, 0))
            FROM predictions pp
            WHERE pp.user_id = u.id
        ), 0)
    """


def _manual_base_sql() -> str:
    return f"""
        COALESCE((
            SELECT gmp2.points
            FROM group_manual_points gmp2
            WHERE gmp2.user_id = u.id AND gmp2.chat_id = {GLOBAL_MANUAL_POINTS_CHAT_ID}
            LIMIT 1
        ), 0)
    """


def resolve_leaderboard_group_chat_id(group_chat_id: int | None = None) -> int | None:
    """Pick the group whose leaderboard should be shown."""
    if group_chat_id is not None and group_chat_id != 0:
        return group_chat_id
    return primary_group_chat_id()


def primary_group_chat_id() -> int | None:
    """Configured alkora group, else the group with the most registered members."""
    from config import primary_group_chat_id as configured_primary
    from group_standings import LEGACY_KM3NA_GROUP_CHAT_ID

    configured = configured_primary()
    if configured is not None:
        return configured

    with get_db() as conn:
        row = conn.execute(
            """
            SELECT chat_id, COUNT(*) AS member_count
            FROM group_members
            WHERE chat_id != ?
            GROUP BY chat_id
            ORDER BY member_count DESC, chat_id ASC
            LIMIT 1
            """,
            (LEGACY_KM3NA_GROUP_CHAT_ID,),
        ).fetchone()
    return int(row["chat_id"]) if row else None


def _default_prediction_group_chat_id() -> int | None:
    """Primary group for league predictions when the user has no stored group."""
    return primary_group_chat_id()


def _has_predictions_sql() -> str:
    return """
        EXISTS (
            SELECT 1
            FROM predictions pp
            WHERE pp.user_id = u.id
        )
    """


def _leaderboard_visibility_sql() -> str:
    """Users who should appear on the leaderboard."""
    manual_base = _manual_base_sql()
    has_predictions = _has_predictions_sql()
    return f"({manual_base}) > 0 OR {has_predictions}"


def _leaderboard_sql(group_chat_id: int | None = None) -> tuple[str, list[object]]:
    manual_base = _manual_base_sql()
    prediction_points = _prediction_points_sql()
    visibility = _leaderboard_visibility_sql()
    params: list[object] = []
    group_filter = ""
    if group_chat_id is not None and group_chat_id != 0:
        group_filter = """
        AND EXISTS (
            SELECT 1
            FROM group_members gm
            WHERE gm.user_id = u.id AND gm.chat_id = ?
        )
        """
        params.append(group_chat_id)
    sql = f"""
        SELECT
            u.id,
            u.telegram_id,
            u.display_name,
            u.username,
            ({manual_base}) + ({prediction_points}) AS total_points,
            COALESCE((
                SELECT COUNT(*)
                FROM predictions pp
                WHERE pp.user_id = u.id
            ), 0) AS predictions_count,
            COALESCE((
                SELECT SUM(CASE WHEN pp.points IN (3, 6) THEN 1 ELSE 0 END)
                FROM predictions pp
                WHERE pp.user_id = u.id
            ), 0) AS exact_hits,
            COALESCE((
                SELECT SUM(CASE WHEN pp.points = 2 THEN 1 ELSE 0 END)
                FROM predictions pp
                WHERE pp.user_id = u.id
            ), 0) AS goal_hits,
            COALESCE((
                SELECT SUM(CASE WHEN pp.points = 1 THEN 1 ELSE 0 END)
                FROM predictions pp
                WHERE pp.user_id = u.id
            ), 0) AS winner_hits
        FROM users u
        WHERE ({visibility})
        {group_filter}
        ORDER BY total_points DESC, predictions_count DESC, u.display_name ASC
    """
    return sql, params


def _row_to_leaderboard_entry(row: sqlite3.Row, rank: int) -> LeaderboardEntry:
    return LeaderboardEntry(
        rank=rank,
        display_name=row["display_name"],
        username=row["username"],
        total_points=row["total_points"],
        predictions_count=row["predictions_count"],
        exact_hits=row["exact_hits"],
        goal_hits=row["goal_hits"],
        winner_hits=row["winner_hits"],
    )


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DATABASE_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    try:
        conn.execute("PRAGMA journal_mode = WAL")
    except sqlite3.Error:
        pass
    return conn


@contextmanager
def get_db() -> Iterator[sqlite3.Connection]:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    try:
        from prediction_backup import backup_before_migrations

        backup_before_migrations()
    except Exception as exc:
        logger.warning("Pre-migration prediction backup skipped: %s", exc)

    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER UNIQUE NOT NULL,
                username TEXT,
                display_name TEXT NOT NULL,
                joined_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS matches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                kickoff_at TEXT,
                home_score INTEGER,
                away_score INTEGER,
                is_open INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS predictions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                match_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL DEFAULT 0,
                home_score INTEGER NOT NULL,
                away_score INTEGER NOT NULL,
                points INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(user_id, match_id, chat_id),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (match_id) REFERENCES matches(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS group_members (
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                joined_at TEXT NOT NULL,
                PRIMARY KEY (chat_id, user_id),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            """
        )
        _migrate_predictions_for_groups(conn)
        _migrate_users_active_group(conn)
        _migrate_predictions_global(conn)
        _migrate_prediction_drafts(conn)
        _migrate_predictions_override(conn)
        _migrate_prediction_exports(conn)
        _migrate_group_manual_points(conn)
        _migrate_global_manual_points(conn)
        _migrate_prediction_doubled(conn)
        _migrate_kickoff_prediction_posts(conn)


def _migrate_kickoff_prediction_posts(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS kickoff_prediction_posts (
            match_id INTEGER PRIMARY KEY,
            posted_at TEXT NOT NULL,
            FOREIGN KEY (match_id) REFERENCES matches(id) ON DELETE CASCADE
        )
        """
    )


def _migrate_prediction_doubled(conn: sqlite3.Connection) -> None:
    columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(predictions)").fetchall()
    }
    if "is_doubled" not in columns:
        conn.execute(
            "ALTER TABLE predictions ADD COLUMN is_doubled INTEGER NOT NULL DEFAULT 0"
        )


@dataclass
class PredictionDraft:
    user_id: int
    match_id: int
    pick: str
    home_team: str
    away_team: str


def _migrate_prediction_drafts(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS prediction_drafts (
            user_id INTEGER PRIMARY KEY,
            match_id INTEGER NOT NULL,
            pick TEXT NOT NULL,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """
    )


def _migrate_predictions_override(conn: sqlite3.Connection) -> None:
    columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(matches)").fetchall()
    }
    if "predictions_override" not in columns:
        conn.execute(
            "ALTER TABLE matches ADD COLUMN predictions_override INTEGER NOT NULL DEFAULT 0"
        )


def _migrate_group_manual_points(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS group_manual_points (
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            points INTEGER NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (chat_id, user_id),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """
    )


def _migrate_global_manual_points(conn: sqlite3.Connection) -> None:
    """Copy per-group manual points to chat_id=0 so totals match across groups."""
    rows = conn.execute(
        """
        SELECT user_id, chat_id, points FROM group_manual_points
        WHERE chat_id != ?
        ORDER BY user_id, chat_id
        """,
        (GLOBAL_MANUAL_POINTS_CHAT_ID,),
    ).fetchall()
    if not rows:
        return

    by_user: dict[int, int] = {}
    for row in rows:
        user_id = int(row["user_id"])
        points = int(row["points"])
        if user_id not in by_user:
            by_user[user_id] = points

    now = datetime.utcnow().isoformat()
    for user_id, points in by_user.items():
        conn.execute(
            """
            INSERT INTO group_manual_points (chat_id, user_id, points, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(chat_id, user_id) DO UPDATE SET
                points = excluded.points,
                updated_at = excluded.updated_at
            """,
            (GLOBAL_MANUAL_POINTS_CHAT_ID, user_id, points, now),
        )


def _migrate_prediction_exports(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS prediction_exports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scope_type TEXT NOT NULL,
            scope_key TEXT NOT NULL,
            scope_label TEXT NOT NULL,
            file_path TEXT NOT NULL,
            match_count INTEGER NOT NULL,
            user_count INTEGER NOT NULL,
            prediction_count INTEGER NOT NULL,
            saved_at TEXT NOT NULL,
            saved_by_telegram_id INTEGER
        )
        """
    )


def _migrate_predictions_global(conn: sqlite3.Connection) -> None:
    columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(predictions)").fetchall()
    }
    if "chat_id" in columns:
        conn.execute("UPDATE predictions SET chat_id = 0 WHERE chat_id != 0")
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_predictions_user_match
        ON predictions(user_id, match_id)
        """
    )


def _migrate_users_active_group(conn: sqlite3.Connection) -> None:
    columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()
    }
    if "active_group_chat_id" not in columns:
        conn.execute("ALTER TABLE users ADD COLUMN active_group_chat_id INTEGER")


def _migrate_predictions_for_groups(conn: sqlite3.Connection) -> None:
    columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(predictions)").fetchall()
    }
    if "chat_id" in columns:
        return
    conn.execute(
        "ALTER TABLE predictions ADD COLUMN chat_id INTEGER NOT NULL DEFAULT 0"
    )


def _score_prediction(
    predicted_home: int,
    predicted_away: int,
    actual_home: int,
    actual_away: int,
    *,
    is_doubled: bool = False,
) -> int:
    return calculate_points(
        predicted_home,
        predicted_away,
        actual_home,
        actual_away,
        is_doubled=is_doubled,
    )


def _prediction_stage(kickoff_at: str | None) -> str | None:
    from knockout_doubles import match_knockout_stage

    return match_knockout_stage(kickoff_at)


def count_user_doubles_in_stage(
    user_id: int,
    stage: str,
    *,
    exclude_match_id: int | None = None,
) -> int:
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT p.match_id, m.kickoff_at
            FROM predictions p
            INNER JOIN matches m ON m.id = p.match_id
            WHERE p.user_id = ? AND p.is_doubled = 1
            """,
            (user_id,),
        ).fetchall()
    total = 0
    for row in rows:
        if exclude_match_id and int(row["match_id"]) == exclude_match_id:
            continue
        if _prediction_stage(row["kickoff_at"]) == stage:
            total += 1
    return total


def double_points_remaining(user_id: int, match_id: int) -> tuple[int, int, str | None]:
    """Return (remaining, limit, stage) for a knockout match."""
    from knockout_doubles import doubles_allowed_for_stage

    match = get_match(match_id)
    if not match:
        return 0, 0, None
    stage = _prediction_stage(match.kickoff_at)
    if not stage:
        return 0, 0, None
    limit = doubles_allowed_for_stage(stage)
    used = count_user_doubles_in_stage(user_id, stage, exclude_match_id=match_id)
    existing = get_user_prediction(user_id, match_id)
    if existing and existing.is_doubled:
        used += 1
    remaining = max(0, limit - used)
    return remaining, limit, stage


def can_offer_double_points(user_id: int, match_id: int) -> bool:
    match = get_match(match_id)
    if not match or not match_accepts_predictions(match):
        return False
    remaining, limit, stage = double_points_remaining(user_id, match_id)
    if not stage or limit <= 0:
        return False
    existing = get_user_prediction(user_id, match_id)
    if existing and existing.is_doubled:
        return True
    return remaining > 0


def validate_double_points(user_id: int, match_id: int, *, enable: bool) -> str | None:
    """Return an error message key from messages.py, or None if allowed."""
    if not enable:
        return None
    match = get_match(match_id)
    if not match:
        return "MATCH_NOT_FOUND"
    if not match_accepts_predictions(match):
        return "MATCH_NO_LONGER_OPEN"
    stage = _prediction_stage(match.kickoff_at)
    if not stage:
        return "DOUBLE_NOT_KNOCKOUT"
    from knockout_doubles import doubles_allowed_for_stage

    limit = doubles_allowed_for_stage(stage)
    if limit <= 0:
        return "DOUBLE_NOT_AVAILABLE_STAGE"
    existing = get_user_prediction(user_id, match_id)
    if existing and existing.is_doubled:
        return None
    used = count_user_doubles_in_stage(user_id, stage, exclude_match_id=match_id)
    if used >= limit:
        return "DOUBLE_LIMIT_REACHED"
    return None


def prediction_is_doubled(user_id: int, match_id: int) -> bool:
    prediction = get_user_prediction(user_id, match_id)
    return bool(prediction and prediction.is_doubled)


def upsert_user(telegram_id: int, username: str | None, display_name: str) -> User:
    now = datetime.utcnow().isoformat()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO users (telegram_id, username, display_name, joined_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(telegram_id) DO UPDATE SET
                username = excluded.username,
                display_name = excluded.display_name
            """,
            (telegram_id, username, display_name, now),
        )
        row = conn.execute(
            "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
    return _row_to_user(row)


def get_user_by_telegram_id(telegram_id: int) -> User | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
    return _row_to_user(row) if row else None


def get_user_by_username(username: str) -> User | None:
    handle = username.strip().lstrip("@")
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE LOWER(username) = LOWER(?)",
            (handle,),
        ).fetchone()
    return _row_to_user(row) if row else None


def set_user_active_group(user_id: int, chat_id: int) -> None:
    if not chat_id:
        return
    register_group_member(chat_id, user_id)
    with get_db() as conn:
        conn.execute(
            "UPDATE users SET active_group_chat_id = ? WHERE id = ?",
            (chat_id, user_id),
        )


def get_user_active_group(user_id: int) -> int | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT active_group_chat_id FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    if row and row["active_group_chat_id"]:
        chat_id = int(row["active_group_chat_id"])
        from group_standings import LEGACY_KM3NA_GROUP_CHAT_ID

        if chat_id == LEGACY_KM3NA_GROUP_CHAT_ID:
            return None
        if not is_group_member(chat_id, user_id):
            clear_user_active_group(user_id)
            return None
        return chat_id
    return None


def add_match(home_team: str, away_team: str, kickoff_at: str | None = None) -> Match:
    now = datetime.utcnow().isoformat()
    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO matches (home_team, away_team, kickoff_at, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (home_team, away_team, kickoff_at, now),
        )
        match_id = cursor.lastrowid
        row = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
    return _row_to_match(row)


def count_bot_users() -> int:
    with get_db() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])


def list_user_telegram_ids(*, exclude: set[int] | None = None) -> list[int]:
    with get_db() as conn:
        rows = conn.execute("SELECT telegram_id FROM users ORDER BY id").fetchall()
    ids = [int(row["telegram_id"]) for row in rows]
    if exclude:
        ids = [telegram_id for telegram_id in ids if telegram_id not in exclude]
    return ids


def get_match(match_id: int) -> Match | None:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
    return _row_to_match(row) if row else None


def get_match_by_teams(home_team: str, away_team: str) -> Match | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM matches WHERE home_team = ? AND away_team = ?",
            (home_team, away_team),
        ).fetchone()
    return _row_to_match(row) if row else None


def resolve_user_ref(user_ref: str) -> User | None:
    ref = user_ref.strip().lstrip("@")
    if ref.isdigit():
        user = get_user_by_telegram_id(int(ref))
        if user:
            return user
    user = get_user_by_username(ref)
    if user:
        return user
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE LOWER(display_name) = LOWER(?) LIMIT 1",
            (ref,),
        ).fetchone()
    if row:
        return _row_to_user(row)

    from config import M2USAB_TELEGRAM_ID, M2USAB_USERNAME

    if ref.lower() == M2USAB_USERNAME:
        user = get_user_by_telegram_id(M2USAB_TELEGRAM_ID)
        if user:
            return user
        return upsert_user(M2USAB_TELEGRAM_ID, M2USAB_USERNAME, "M2usab")
    return None


def ensure_user_ref(user_ref: str) -> User | None:
    """Resolve user for admin points — creates a row from Telegram ID if needed."""
    user = resolve_user_ref(user_ref)
    if user:
        return user
    from group_standings import resolve_excel_user

    user = resolve_excel_user(user_ref)
    if user:
        return user
    ref = user_ref.strip().lstrip("@")
    if ref.isdigit():
        return upsert_user(int(ref), None, ref)
    return None


def set_global_manual_points(user_id: int, points: int) -> None:
    now = datetime.utcnow().isoformat()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO group_manual_points (chat_id, user_id, points, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(chat_id, user_id) DO UPDATE SET
                points = excluded.points,
                updated_at = excluded.updated_at
            """,
            (GLOBAL_MANUAL_POINTS_CHAT_ID, user_id, points, now),
        )


def set_group_manual_points(chat_id: int, user_id: int, points: int) -> None:
    """Set global manual base points — same score in every group leaderboard."""
    if chat_id:
        register_group_member(chat_id, user_id)
    set_global_manual_points(user_id, points)


def user_scored_prediction_points(user_id: int) -> int:
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT COALESCE(SUM(COALESCE(points, 0)), 0)
            FROM predictions
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()
    return int(row[0] or 0)


def get_group_manual_points(chat_id: int, user_id: int) -> int | None:
    lookup_chat_id = (
        GLOBAL_MANUAL_POINTS_CHAT_ID
        if chat_id != GLOBAL_MANUAL_POINTS_CHAT_ID
        else chat_id
    )
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT points FROM group_manual_points
            WHERE chat_id = ? AND user_id = ?
            """,
            (lookup_chat_id, user_id),
        ).fetchone()
    return int(row["points"]) if row else None


def set_group_manual_points_for_total(
    chat_id: int, user_id: int, target_total: int
) -> None:
    """Set manual base once so target_total = base + existing scored prediction points."""
    base = max(0, target_total - user_scored_prediction_points(user_id))
    set_group_manual_points(chat_id, user_id, base)


def get_user_points_breakdown(user_id: int) -> dict[str, int]:
    manual = get_group_manual_points(GLOBAL_MANUAL_POINTS_CHAT_ID, user_id) or 0
    prediction = user_scored_prediction_points(user_id)
    return {
        "manual_base": manual,
        "prediction_points": prediction,
        "total": manual + prediction,
    }


def add_group_manual_points(chat_id: int, user_id: int, delta: int) -> int:
    """Add to manual base. Returns new base."""
    current = get_group_manual_points(GLOBAL_MANUAL_POINTS_CHAT_ID, user_id) or 0
    new_base = max(0, current + delta)
    set_group_manual_points(chat_id, user_id, new_base)
    return new_base


def bulk_set_group_manual_points_for_total(
    chat_id: int,
    standings: list[tuple[str, int]],
) -> tuple[list[str], list[str]]:
    """Set manual base so each user's leaderboard total matches target."""
    applied: list[str] = []
    not_found: list[str] = []
    for user_ref, target_total in standings:
        user = ensure_user_ref(user_ref)
        if not user:
            not_found.append(user_ref)
            continue
        set_group_manual_points_for_total(chat_id, user.id, target_total)
        breakdown = get_user_points_breakdown(user.id)
        label = user.display_name
        if user.username:
            label += f" (@{user.username})"
        applied.append(
            f"{label}: {target_total} إجمالي "
            f"(أساس {breakdown['manual_base']} + توقعات {breakdown['prediction_points']})"
        )
    return applied, not_found


def bulk_set_group_manual_points(
    chat_id: int,
    standings: list[tuple[str, int]],
) -> tuple[list[str], list[str]]:
    """Apply manual points. Returns (applied lines, not_found refs)."""
    applied: list[str] = []
    not_found: list[str] = []
    for user_ref, points in standings:
        user = ensure_user_ref(user_ref)
        if not user:
            not_found.append(user_ref)
            continue
        set_group_manual_points(chat_id, user.id, points)
        label = user.display_name
        if user.username:
            label += f" (@{user.username})"
        applied.append(f"{label}: {points}")
    return applied, not_found


def reset_all_user_points() -> dict[str, int]:
    """Zero manual base points and clear match scores. Keeps users and predictions."""
    from group_standings import EXCEL_ALWAYS_INCLUDE_USERS

    now = datetime.utcnow().isoformat()
    user_ids: set[int] = set()
    with get_db() as conn:
        for row in conn.execute("SELECT id FROM users"):
            user_ids.add(int(row[0]))
        for row in conn.execute("SELECT DISTINCT user_id FROM predictions"):
            user_ids.add(int(row[0]))
        for row in conn.execute("SELECT DISTINCT user_id FROM group_members"):
            user_ids.add(int(row[0]))
        pred_cleared = conn.execute(
            "UPDATE predictions SET points = NULL WHERE points IS NOT NULL"
        ).rowcount
        conn.execute("DELETE FROM group_manual_points")

    for ref in EXCEL_ALWAYS_INCLUDE_USERS:
        user = ensure_user_ref(ref)
        if user:
            user_ids.add(user.id)

    with get_db() as conn:
        for uid in user_ids:
            conn.execute(
                """
                INSERT INTO group_manual_points (chat_id, user_id, points, updated_at)
                VALUES (?, ?, 0, ?)
                ON CONFLICT(chat_id, user_id) DO UPDATE SET
                    points = 0,
                    updated_at = excluded.updated_at
                """,
                (GLOBAL_MANUAL_POINTS_CHAT_ID, uid, now),
            )

    logger.info(
        "Reset all user points: %d users, %d prediction scores cleared",
        len(user_ids),
        pred_cleared,
    )
    return {
        "users_zeroed": len(user_ids),
        "prediction_scores_cleared": pred_cleared,
    }


def purge_legacy_km3na_group() -> int:
    """Remove leftover K m3na group memberships from the database."""
    from group_standings import LEGACY_KM3NA_GROUP_CHAT_ID

    chat_id = LEGACY_KM3NA_GROUP_CHAT_ID
    with get_db() as conn:
        removed = conn.execute(
            "DELETE FROM group_members WHERE chat_id = ?",
            (chat_id,),
        ).rowcount
        conn.execute(
            """
            UPDATE users SET active_group_chat_id = NULL
            WHERE active_group_chat_id = ?
            """,
            (chat_id,),
        )
    if removed:
        logger.info("Purged %d legacy K m3na group membership(s)", removed)
    return removed


def clear_all_groups() -> dict[str, int]:
    """Remove all group memberships. Keeps users, predictions, and manual points."""
    from prediction_persistence import mark_groups_cleared

    with get_db() as conn:
        members = int(conn.execute("SELECT COUNT(*) FROM group_members").fetchone()[0])
        conn.execute("DELETE FROM group_members")
        active = conn.execute(
            "UPDATE users SET active_group_chat_id = NULL WHERE active_group_chat_id IS NOT NULL"
        ).rowcount

    mark_groups_cleared()
    logger.info("Cleared all groups: %d memberships, %d active groups", members, active)
    return {
        "group_members": members,
        "active_groups_cleared": active,
    }


def list_matches(
    open_only: bool = False,
    limit: int | None = None,
    on_date: str | None = None,
) -> list[Match]:
    from worldcup2026 import match_on_day

    query = "SELECT * FROM matches"
    clauses: list[str] = []
    params: list[object] = []

    if on_date:
        next_date = (
            datetime.fromisoformat(on_date) + timedelta(days=1)
        ).strftime("%Y-%m-%d")
        clauses.append("(kickoff_at LIKE ? OR kickoff_at LIKE ?)")
        params.extend([f"{on_date}%", f"{next_date}%"])

    if clauses:
        query += " WHERE " + " AND ".join(clauses)

    query += " ORDER BY kickoff_at ASC, id ASC"
    if limit is not None and not open_only and not on_date:
        query += " LIMIT ?"
        params.append(limit)

    with get_db() as conn:
        rows = conn.execute(query, params).fetchall()
    matches = [_row_to_match(row) for row in rows]
    if on_date:
        matches = [
            m for m in matches if m.kickoff_at and match_on_day(m.kickoff_at, on_date)
        ]
    if open_only:
        matches = [m for m in matches if match_accepts_predictions(m)]
        if limit is not None:
            matches = matches[:limit]
    elif limit is not None and on_date:
        matches = matches[:limit]
    return matches


def count_matches(open_only: bool = False, on_date: str | None = None) -> int:
    if open_only:
        return len(list_predictable_matches(on_date=on_date))
    if on_date:
        return len(list_matches(open_only=False, on_date=on_date))
    with get_db() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0])


def match_has_started(match: Match, *, now: datetime | None = None) -> bool:
    from worldcup2026 import safe_kickoff_datetime

    kickoff = safe_kickoff_datetime(match.kickoff_at)
    if kickoff is None:
        return False
    check = now or datetime.utcnow()
    return kickoff <= check


# Predictions open only in the 72 hours before kickoff.
PREDICTION_WINDOW_HOURS = 72


def match_in_prediction_window(match: Match, *, now: datetime | None = None) -> bool:
    """True when kickoff is still upcoming and within the next 72 hours."""
    from worldcup2026 import safe_kickoff_datetime

    kickoff = safe_kickoff_datetime(match.kickoff_at)
    if kickoff is None:
        return False
    check = now or datetime.utcnow()
    if kickoff <= check:
        return False
    return kickoff <= check + timedelta(hours=PREDICTION_WINDOW_HOURS)


def next_upcoming_league_match_for_club(
    club: str,
    *,
    now: datetime | None = None,
) -> Match | None:
    """Soonest future calendar match for a tracked club (no result yet)."""
    from fixture_sync import all_league_fixtures
    from worldcup2026 import safe_kickoff_datetime

    allowed = {(f.home, f.away) for f in all_league_fixtures()}
    check = now or datetime.utcnow()
    candidates: list[tuple[datetime, Match]] = []
    for match in list_matches(open_only=False, limit=None):
        if club not in (match.home_team, match.away_team):
            continue
        if (match.home_team, match.away_team) not in allowed:
            continue
        if match.home_score is not None and match.away_score is not None:
            continue
        # Respect admin /closematch lock.
        if match.predictions_override and not match.is_open:
            continue
        kickoff = safe_kickoff_datetime(match.kickoff_at)
        if kickoff is None or kickoff <= check:
            continue
        candidates.append((kickoff, match))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1].id))
    return candidates[0][1]


def match_is_next_for_tracked_club(
    match: Match,
    *,
    now: datetime | None = None,
) -> bool:
    """True when this fixture is the next upcoming match for RM/Barça/PL club."""
    from league_season import LEAGUE_TEAMS

    for club in LEAGUE_TEAMS:
        if club not in (match.home_team, match.away_team):
            continue
        nxt = next_upcoming_league_match_for_club(club, now=now)
        if nxt is not None and nxt.id == match.id:
            return True
    return False


def match_is_champions_league(match: Match) -> bool:
    from league_season import CHAMPIONS_LEAGUE_LABEL

    return CHAMPIONS_LEAGUE_LABEL in (match.kickoff_at or "")


def match_accepts_predictions(match: Match, *, now: datetime | None = None) -> bool:
    # Admin /openmatch or /closematch locks is_open; respect that choice.
    if match.predictions_override:
        return bool(match.is_open)
    if match.home_score is not None and match.away_score is not None:
        return False
    from fixture_sync import is_cancelled_fixture

    if is_cancelled_fixture(match):
        return False
    if match_has_started(match, now=now):
        return False
    # 72h window, OR each tracked club's next *domestic* fixture (gap-fill so a
    # club never disappears between matchweeks). Champions League waits for the
    # 72h window — never gap-fill UCL early.
    if not match_in_prediction_window(match, now=now):
        if match_is_champions_league(match):
            return False
        if not match_is_next_for_tracked_club(match, now=now):
            return False
    # `is_open` is synced to wall-clock kickoff. When `now` is injected (tests /
    # simulation), trust kickoff + window / gap-fill rules above.
    if now is None and not match.is_open:
        return False
    return True


def list_predictable_matches(
    limit: int | None = 25,
    on_date: str | None = None,
    *,
    match_day_only: bool = True,
) -> list[Match]:
    from worldcup2026 import current_match_day

    sync_match_open_flags()
    day: str | None
    if match_day_only:
        day = on_date or current_match_day()
    else:
        day = on_date
    return list_matches(open_only=True, on_date=day, limit=limit)


def resolve_active_match_day(
    start_day: str | None = None,
    *,
    max_days: int = 45,
) -> str | None:
    """First match-day from start_day with at least one open predictable match."""
    from worldcup2026 import current_match_day

    day = start_day or current_match_day()
    for _ in range(max_days):
        if list_predictable_matches(on_date=day, limit=1, match_day_only=True):
            return day
        day = (datetime.fromisoformat(day) + timedelta(days=1)).strftime("%Y-%m-%d")
    return None


def list_active_day_predictable_matches(
    limit: int | None = 25,
) -> tuple[str | None, list[Match]]:
    day = resolve_active_match_day()
    if not day:
        return None, []
    return day, list_predictable_matches(on_date=day, limit=limit, match_day_only=True)


def is_league_season_loaded() -> bool:
    from league_season import (
        CHAMPIONS_LEAGUE_LABEL,
        LOCAL_LA_LIGA_LABEL,
        LOCAL_PL_LABEL,
    )

    with get_db() as conn:
        row = conn.execute(
            """
            SELECT 1 FROM matches
            WHERE kickoff_at LIKE ?
               OR kickoff_at LIKE ?
               OR kickoff_at LIKE ?
            LIMIT 1
            """,
            (
                f"%{LOCAL_LA_LIGA_LABEL}%",
                f"%{LOCAL_PL_LABEL}%",
                f"%{CHAMPIONS_LEAGUE_LABEL}%",
            ),
        ).fetchone()
    return row is not None


def list_next_open_match_per_league_club(
    *,
    now: datetime | None = None,
) -> list[Match]:
    """League/UCL matches open for prediction.

    Includes:
    - every calendar fixture inside the 72h window (league + UCL), and
    - each tracked club's next upcoming *domestic* fixture (gap-fill), so a
      club never vanishes when domestic fixtures were not seeded far enough
      ahead. Champions League is never gap-filled outside the 72h window.

    Head-to-heads between tracked clubs appear once.
    """
    from fixture_sync import all_league_fixtures
    from league_season import LEAGUE_TEAMS

    LEAGUE_SEASON_FIXTURES = all_league_fixtures()
    # Insert any missing season fixtures (e.g. UCL after a domestic-only seed).
    seed_league_season_matches()
    sync_match_open_flags()
    allowed = {(f.home, f.away) for f in LEAGUE_SEASON_FIXTURES}
    league_teams = set(LEAGUE_TEAMS)
    check = now or datetime.utcnow()
    open_matches = [
        m
        for m in list_matches(open_only=False, limit=None)
        if (m.home_team, m.away_team) in allowed
        and (m.home_team in league_teams or m.away_team in league_teams)
        and match_accepts_predictions(m, now=check)
    ]
    # Explicit gap-fill: domestic next match only (UCL stays behind 72h).
    seen_ids = {m.id for m in open_matches}
    for club in LEAGUE_TEAMS:
        if any(club in (m.home_team, m.away_team) for m in open_matches):
            continue
        nxt = next_upcoming_league_match_for_club(club, now=check)
        if (
            nxt is not None
            and nxt.id not in seen_ids
            and match_accepts_predictions(nxt, now=check)
        ):
            open_matches.append(nxt)
            seen_ids.add(nxt.id)
    open_matches.sort(key=lambda m: (m.kickoff_at or "", m.id))

    # Drop duplicate head-to-head rows (same pair / same kickoff).
    ordered: list[Match] = []
    ordered_ids: set[int] = set()
    for match in open_matches:
        if match.id in ordered_ids:
            continue
        ordered_ids.add(match.id)
        ordered.append(match)
    return ordered


def backfill_match_kickoff_times() -> int:
    from fixture_sync import all_league_fixtures, closest_fixture
    from league_season import league_kickoff_label
    from worldcup2026 import WORLD_CUP_2026_FIXTURES, kickoff_label

    LEAGUE_SEASON_FIXTURES = all_league_fixtures()

    by_date: dict[tuple[str, str, str], str] = {}
    by_pair: dict[tuple[str, str], str] = {}
    league_pairs: dict[tuple[str, str], list] = {}
    for fixture in WORLD_CUP_2026_FIXTURES:
        label = kickoff_label(fixture)
        by_date[(fixture.home, fixture.away, fixture.date)] = label
        by_pair[(fixture.home, fixture.away)] = label
    for fixture in LEAGUE_SEASON_FIXTURES:
        label = league_kickoff_label(fixture)
        by_date[(fixture.home, fixture.away, fixture.date)] = label
        by_pair[(fixture.home, fixture.away)] = label
        league_pairs.setdefault((fixture.home, fixture.away), []).append(fixture)

    updated = 0
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, home_team, away_team, kickoff_at FROM matches"
        ).fetchall()
        for row in rows:
            kickoff = row["kickoff_at"] or ""
            date_part = kickoff.split(" · ", 1)[0].strip()
            date_only = date_part[:10] if date_part else ""
            new_kickoff = by_date.get(
                (row["home_team"], row["away_team"], date_only)
            ) or by_pair.get((row["home_team"], row["away_team"]))
            pair_fixtures = league_pairs.get((row["home_team"], row["away_team"]), [])
            if len({(f.kickoff_utc, f.group) for f in pair_fixtures}) > 1:
                new_kickoff = league_kickoff_label(closest_fixture(pair_fixtures, kickoff))
            if new_kickoff and new_kickoff != kickoff:
                conn.execute(
                    "UPDATE matches SET kickoff_at = ? WHERE id = ?",
                    (new_kickoff, row["id"]),
                )
                updated += 1
    if updated:
        sync_match_open_flags()
    return updated


def _seed_fixtures(
    fixtures: list[object],
    *,
    label_for: Callable[[object], str],
    kickoff_for: Callable[[str], datetime],
) -> dict[str, int]:
    now = datetime.utcnow()
    added = 0
    skipped = 0
    closed = 0

    with get_db() as conn:
        for fixture in fixtures:
            kickoff_at = label_for(fixture)
            existing = conn.execute(
                """
                SELECT id FROM matches
                WHERE home_team = ? AND away_team = ? AND kickoff_at LIKE ?
                """,
                (fixture.home, fixture.away, f"{fixture.date}%"),
            ).fetchone()
            if existing:
                skipped += 1
                continue

            is_open = kickoff_for(kickoff_at) > now
            if not is_open:
                closed += 1

            conn.execute(
                """
                INSERT INTO matches (home_team, away_team, kickoff_at, is_open, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    fixture.home,
                    fixture.away,
                    kickoff_at,
                    int(is_open),
                    now.isoformat(),
                ),
            )
            added += 1

    return {"added": added, "skipped": skipped, "closed": closed}


def seed_world_cup_matches() -> dict[str, int]:
    from worldcup2026 import WORLD_CUP_2026_FIXTURES, kickoff_datetime, kickoff_label

    return _seed_fixtures(
        WORLD_CUP_2026_FIXTURES,
        label_for=kickoff_label,
        kickoff_for=kickoff_datetime,
    )


def seed_league_season_matches() -> dict[str, int]:
    from fixture_sync import all_league_fixtures, closest_fixture
    from league_season import league_kickoff_datetime, league_kickoff_label

    LEAGUE_SEASON_FIXTURES = all_league_fixtures()
    pair_fixtures: dict[tuple[str, str], list] = {}
    for fixture in LEAGUE_SEASON_FIXTURES:
        pair_fixtures.setdefault((fixture.home, fixture.away), []).append(fixture)

    now = datetime.utcnow()
    added = 0
    updated = 0
    skipped = 0
    closed = 0

    with get_db() as conn:
        for fixture in LEAGUE_SEASON_FIXTURES:
            kickoff_at = league_kickoff_label(fixture)
            rows = conn.execute(
                """
                SELECT id, kickoff_at, home_score, away_score FROM matches
                WHERE home_team = ? AND away_team = ?
                ORDER BY id
                """,
                (fixture.home, fixture.away),
            ).fetchall()
            siblings = pair_fixtures[(fixture.home, fixture.away)]
            if len({(f.kickoff_utc, f.group) for f in siblings}) > 1:
                # The same teams can meet again in another competition.
                rows = [
                    row for row in rows
                    if (
                        closest_fixture(siblings, row["kickoff_at"]).kickoff_utc,
                        closest_fixture(siblings, row["kickoff_at"]).group,
                    ) == (fixture.kickoff_utc, fixture.group)
                ]
            if rows:
                # Prefer a scored row as the canonical fixture when duplicates exist.
                primary = rows[0]
                for row in rows:
                    if row["home_score"] is not None and row["away_score"] is not None:
                        primary = row
                        break
                if primary["kickoff_at"] != kickoff_at:
                    is_open = league_kickoff_datetime(kickoff_at) > now
                    if primary["home_score"] is not None and primary["away_score"] is not None:
                        is_open = False
                    override = conn.execute(
                        "SELECT is_open, predictions_override FROM matches WHERE id = ?",
                        (primary["id"],),
                    ).fetchone()
                    if override and override["predictions_override"]:
                        is_open = bool(override["is_open"])
                    conn.execute(
                        """
                        UPDATE matches
                        SET kickoff_at = ?, is_open = ?
                        WHERE id = ?
                        """,
                        (kickoff_at, int(is_open), primary["id"]),
                    )
                    updated += 1
                else:
                    skipped += 1
                # Merge duplicate same-pair rows onto the primary so ESPN results
                # and predictions share one match id.
                for dup in rows:
                    if dup["id"] == primary["id"]:
                        continue
                    # Copy a finished score onto the primary when it is missing.
                    if (
                        primary["home_score"] is None
                        and dup["home_score"] is not None
                        and dup["away_score"] is not None
                    ):
                        conn.execute(
                            """
                            UPDATE matches
                            SET home_score = ?, away_score = ?, is_open = 0
                            WHERE id = ?
                            """,
                            (dup["home_score"], dup["away_score"], primary["id"]),
                        )
                        primary = conn.execute(
                            "SELECT id, kickoff_at, home_score, away_score "
                            "FROM matches WHERE id = ?",
                            (primary["id"],),
                        ).fetchone()
                    # Move predictions from the duplicate onto the primary.
                    dup_preds = conn.execute(
                        """
                        SELECT id, user_id, chat_id FROM predictions
                        WHERE match_id = ?
                        """,
                        (dup["id"],),
                    ).fetchall()
                    for pred in dup_preds:
                        exists = conn.execute(
                            """
                            SELECT 1 FROM predictions
                            WHERE user_id = ? AND match_id = ? AND chat_id = ?
                            LIMIT 1
                            """,
                            (pred["user_id"], primary["id"], pred["chat_id"]),
                        ).fetchone()
                        if exists:
                            conn.execute(
                                "DELETE FROM predictions WHERE id = ?",
                                (pred["id"],),
                            )
                        else:
                            conn.execute(
                                "UPDATE predictions SET match_id = ? WHERE id = ?",
                                (primary["id"], pred["id"]),
                            )
                    conn.execute(
                        "DELETE FROM prediction_drafts WHERE match_id = ?",
                        (dup["id"],),
                    )
                    conn.execute(
                        "DELETE FROM kickoff_prediction_posts WHERE match_id = ?",
                        (dup["id"],),
                    )
                    conn.execute("DELETE FROM matches WHERE id = ?", (dup["id"],))
                    updated += 1
                continue

            is_open = league_kickoff_datetime(kickoff_at) > now
            if not is_open:
                closed += 1
            conn.execute(
                """
                INSERT INTO matches (home_team, away_team, kickoff_at, is_open, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    fixture.home,
                    fixture.away,
                    kickoff_at,
                    int(is_open),
                    now.isoformat(),
                ),
            )
            added += 1

    removed = reconcile_league_season_matches()
    sync_match_open_flags()
    return {
        "added": added,
        "updated": updated,
        "skipped": skipped,
        "closed": closed,
        "removed": removed,
    }


def reconcile_league_season_matches() -> int:
    """Remove stale league-club fixtures that are no longer in the calendar.

    Keeps rows that still have predictions (closes them instead of deleting).
    Canonicalizes Arabic aliases so old spellings (e.g. آرسنال–بي إس في) still purge.
    """
    from fixture_sync import all_league_fixtures
    from league_season import LEAGUE_TEAMS
    from teams_ar import canonical_team_name

    allowed = {(f.home, f.away) for f in all_league_fixtures()}
    league_teams = set(LEAGUE_TEAMS)
    removed = 0
    closed = 0
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, home_team, away_team FROM matches"
        ).fetchall()
        for row in rows:
            home_raw = row["home_team"]
            away_raw = row["away_team"]
            home = canonical_team_name(home_raw)
            away = canonical_team_name(away_raw)
            if home not in league_teams and away not in league_teams:
                continue
            if (home, away) in allowed:
                # Fix alias spelling on the row if needed.
                if (home_raw, away_raw) != (home, away):
                    conn.execute(
                        "UPDATE matches SET home_team = ?, away_team = ? WHERE id = ?",
                        (home, away, row["id"]),
                    )
                continue
            pred_count = conn.execute(
                "SELECT COUNT(*) FROM predictions WHERE match_id = ?",
                (row["id"],),
            ).fetchone()[0]
            if pred_count:
                conn.execute(
                    "UPDATE matches SET is_open = 0 WHERE id = ?",
                    (row["id"],),
                )
                closed += 1
                continue
            conn.execute(
                "DELETE FROM prediction_drafts WHERE match_id = ?",
                (row["id"],),
            )
            conn.execute("DELETE FROM matches WHERE id = ?", (row["id"],))
            removed += 1
    if closed:
        sync_match_open_flags()
    return removed


def ensure_season_seeded() -> dict[str, int]:
    if count_matches() == 0:
        return seed_league_season_matches()
    return {"added": 0, "skipped": count_matches(), "closed": 0}


def ensure_world_cup_seeded() -> dict[str, int]:
    """Backward-compatible alias — new installs seed the league season."""
    return ensure_season_seeded()


def _row_get(row: sqlite3.Row, key: str, default: object = None) -> object:
    try:
        return row[key]
    except (IndexError, KeyError):
        return default


def sync_match_open_flags() -> int:
    from fixture_sync import cancelled_fixture_keys
    from worldcup2026 import safe_kickoff_datetime

    now = datetime.utcnow()
    updated = 0
    cancelled = cancelled_fixture_keys()
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT id, home_team, away_team, kickoff_at, home_score, away_score,
                   is_open, predictions_override
            FROM matches
            """
        ).fetchall()
        for row in rows:
            if bool(_row_get(row, "predictions_override", 0)):
                continue
            if (row["home_team"], row["away_team"], row["kickoff_at"]) in cancelled:
                should_open = False
            elif row["home_score"] is not None and row["away_score"] is not None:
                should_open = False
            elif not row["kickoff_at"]:
                should_open = True
            else:
                kickoff = safe_kickoff_datetime(row["kickoff_at"])
                should_open = True if kickoff is None else kickoff > now
            if bool(row["is_open"]) != should_open:
                conn.execute(
                    "UPDATE matches SET is_open = ? WHERE id = ?",
                    (int(should_open), row["id"]),
                )
                updated += 1
    return updated


def migrate_team_names_to_arabic() -> dict[str, int]:
    from teams_ar import GROUP_EN_TO_AR, normalize_team_name

    updated = 0
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, home_team, away_team, kickoff_at FROM matches"
        ).fetchall()
        for row in rows:
            home = normalize_team_name(row["home_team"])
            away = normalize_team_name(row["away_team"])
            kickoff = row["kickoff_at"]
            if kickoff and " · " in kickoff:
                date_part, group_part = kickoff.split(" · ", 1)
                group_part = GROUP_EN_TO_AR.get(group_part, group_part)
                kickoff = f"{date_part} · {group_part}"

            if (
                home != row["home_team"]
                or away != row["away_team"]
                or kickoff != row["kickoff_at"]
            ):
                conn.execute(
                    """
                    UPDATE matches
                    SET home_team = ?, away_team = ?, kickoff_at = ?
                    WHERE id = ?
                    """,
                    (home, away, kickoff, row["id"]),
                )
                updated += 1

    return {"updated": updated}


def close_match(match_id: int) -> None:
    """Close predictions and lock against sync_match_open_flags reopening."""
    with get_db() as conn:
        conn.execute(
            "UPDATE matches SET is_open = 0, predictions_override = 1 WHERE id = ?",
            (match_id,),
        )


def open_match(match_id: int, *, clear_result: bool = False) -> Match | None:
    from results_sync import restore_match_result_from_espn

    match = get_match(match_id)
    if not match:
        return None
    with get_db() as conn:
        if clear_result:
            conn.execute(
                """
                UPDATE matches
                SET is_open = 1, predictions_override = 1,
                    home_score = NULL, away_score = NULL
                WHERE id = ?
                """,
                (match_id,),
            )
        else:
            conn.execute(
                """
                UPDATE matches
                SET is_open = 1, predictions_override = 1
                WHERE id = ?
                """,
                (match_id,),
            )

    restore_match_result_from_espn(match_id)
    recalculate_all_prediction_points()
    return get_match(match_id)


def set_match_result(
    match_id: int,
    home_score: int,
    away_score: int,
    *,
    home_team: str | None = None,
    away_team: str | None = None,
) -> Match | None:
    existing = get_match(match_id)
    # Keep late predictions open only if admin forced open (not /closematch).
    keep_open = bool(
        existing and existing.predictions_override and existing.is_open
    )
    scored = 0
    with get_db() as conn:
        if home_team is not None and away_team is not None:
            conn.execute(
                """
                UPDATE matches
                SET home_score = ?, away_score = ?, is_open = ?,
                    home_team = ?, away_team = ?
                WHERE id = ?
                """,
                (home_score, away_score, int(keep_open), home_team, away_team, match_id),
            )
        else:
            conn.execute(
                """
                UPDATE matches
                SET home_score = ?, away_score = ?, is_open = ?
                WHERE id = ?
                """,
                (home_score, away_score, int(keep_open), match_id),
            )
        predictions = conn.execute(
            "SELECT id, home_score, away_score, is_doubled FROM predictions WHERE match_id = ?",
            (match_id,),
        ).fetchall()
        for prediction in predictions:
            points = _score_prediction(
                prediction["home_score"],
                prediction["away_score"],
                home_score,
                away_score,
                is_doubled=bool(prediction["is_doubled"]),
            )
            conn.execute(
                "UPDATE predictions SET points = ? WHERE id = ?",
                (points, prediction["id"]),
            )
            scored += 1
        row = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
    from knockout_teams import sync_knockout_team_names

    sync_knockout_team_names()
    sync_predictors_to_group_members()
    match = _row_to_match(row) if row else None
    if match is not None:
        # Attach for admin feedback; not persisted.
        setattr(match, "_predictions_scored", scored)
    return match


def count_unscored_finished_predictions() -> int:
    """Predictions still missing points on matches that already have a result."""
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS n
            FROM predictions p
            INNER JOIN matches m ON m.id = p.match_id
            WHERE m.home_score IS NOT NULL
              AND m.away_score IS NOT NULL
              AND p.points IS NULL
            """
        ).fetchone()
    return int(row["n"] if row else 0)


def count_finished_matches_missing_results(*, now: datetime | None = None) -> int:
    """Started fixtures that still have no home/away score."""
    from worldcup2026 import safe_kickoff_datetime

    check = now or datetime.utcnow()
    missing = 0
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT id, kickoff_at FROM matches
            WHERE kickoff_at IS NOT NULL
              AND (home_score IS NULL OR away_score IS NULL)
            """
        ).fetchall()
    for row in rows:
        kickoff = safe_kickoff_datetime(row["kickoff_at"])
        if kickoff is not None and kickoff <= check:
            missing += 1
    return missing


def refresh_finished_match_scores() -> int:
    """Import ESPN results for started matches and recalculate all prediction points."""
    stats = sync_live_match_scores(full_scan=False)
    return int(stats.get("results_updated", 0) or 0)


def score_all_finished_matches() -> dict[str, int]:
    """Import ESPN results and recalculate points for every user prediction."""
    return sync_live_match_scores(full_scan=True)


def sync_live_match_scores(*, full_scan: bool = False) -> dict[str, int]:
    """Poll ESPN for finished scores and update prediction points."""
    from results_sync import (
        clear_scoreboard_cache,
        import_results_for_finished_matches,
        restore_missing_override_results,
        sync_match_results_from_espn,
    )

    clear_scoreboard_cache()
    sync_match_open_flags()
    imported = import_results_for_finished_matches()
    if full_scan:
        espn = sync_match_results_from_espn()
    else:
        espn = sync_match_results_from_espn(days_back=14, days_ahead=1)
    restored = restore_missing_override_results()
    # Always rescore every finished match so admin /setresult and ESPN imports
    # never leave predictions with NULL points.
    recalculated = recalculate_all_prediction_points()
    still_unscored = count_unscored_finished_predictions()
    if still_unscored:
        logger.warning(
            "After rescore, %d prediction(s) still have NULL points on finished matches",
            still_unscored,
        )
        recalculated += recalculate_all_prediction_points()
    from knockout_teams import sync_knockout_team_names

    knockout_resolved = sync_knockout_team_names()
    return {
        "results_updated": espn["updated"] + imported,
        "results_imported": imported,
        "results_rescored": espn.get("rescored", 0),
        "override_restored": restored,
        "predictions_scored": recalculated,
        "predictions_unscored": count_unscored_finished_predictions(),
        "matches_missing_results": count_finished_matches_missing_results(),
        "espn_skipped": espn["skipped"],
        "knockout_teams_resolved": knockout_resolved,
    }


def rescore_match_predictions(match_id: int) -> int:
    """Recalculate points for every prediction on a finished match."""
    match = get_match(match_id)
    if not match or match.home_score is None or match.away_score is None:
        return 0
    updated = 0
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, home_score, away_score, is_doubled FROM predictions WHERE match_id = ?",
            (match_id,),
        ).fetchall()
        for row in rows:
            points = _score_prediction(
                row["home_score"],
                row["away_score"],
                match.home_score,
                match.away_score,
                is_doubled=bool(row["is_doubled"]),
            )
            conn.execute(
                "UPDATE predictions SET points = ? WHERE id = ?",
                (points, row["id"]),
            )
            updated += 1
    return updated


def recalculate_all_prediction_points() -> int:
    updated = 0
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT p.id, p.home_score, p.away_score, p.is_doubled,
                   m.home_score AS ah, m.away_score AS aa
            FROM predictions p
            INNER JOIN matches m ON m.id = p.match_id
            WHERE m.home_score IS NOT NULL AND m.away_score IS NOT NULL
            """
        ).fetchall()
        for row in rows:
            points = _score_prediction(
                row["home_score"],
                row["away_score"],
                row["ah"],
                row["aa"],
                is_doubled=bool(row["is_doubled"]),
            )
            conn.execute(
                "UPDATE predictions SET points = ? WHERE id = ?",
                (points, row["id"]),
            )
            updated += 1
    return updated


def merge_prediction_if_missing(
    user_id: int,
    match_id: int,
    home_score: int,
    away_score: int,
    *,
    points: int | None = None,
) -> str:
    """Insert missing prediction only — never overwrite an existing pick."""
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT id, points FROM predictions
            WHERE user_id = ? AND match_id = ?
            LIMIT 1
            """,
            (user_id, match_id),
        ).fetchone()
        if row:
            if points is not None and row["points"] is None:
                conn.execute(
                    "UPDATE predictions SET points = ? WHERE id = ?",
                    (points, row["id"]),
                )
                return "points_updated"
            return "skipped"

    try:
        save_prediction(
            user_id,
            match_id,
            home_score,
            away_score,
            allow_closed=True,
        )
    except ValueError:
        return "skipped"

    if points is not None:
        with get_db() as conn:
            conn.execute(
                """
                UPDATE predictions SET points = ?
                WHERE user_id = ? AND match_id = ?
                """,
                (points, user_id, match_id),
            )
    return "merged"


def save_prediction(
    user_id: int,
    match_id: int,
    home_score: int,
    away_score: int,
    *,
    allow_closed: bool = False,
    is_doubled: bool = False,
) -> tuple[Prediction, bool]:
    """Save one global prediction per user per match. Returns (prediction, was_update)."""
    match = get_match(match_id)
    if not match:
        raise ValueError("match_not_found")
    if not allow_closed and not match_accepts_predictions(match):
        raise ValueError("match_not_open")

    error_key = validate_double_points(user_id, match_id, enable=is_doubled)
    if error_key:
        raise ValueError(error_key)

    now = datetime.utcnow().isoformat()
    doubled_int = int(is_doubled)
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT id FROM predictions
            WHERE user_id = ? AND match_id = ?
            ORDER BY updated_at DESC, id DESC
            """,
            (user_id, match_id),
        ).fetchall()
        was_update = bool(rows)
        if rows:
            keep_id = rows[0]["id"]
            if len(rows) > 1:
                logger.warning(
                    "Duplicate predictions for user %s match %s — keeping id %s only",
                    user_id,
                    match_id,
                    keep_id,
                )
            if match.home_score is not None and match.away_score is not None:
                points = _score_prediction(
                    home_score,
                    away_score,
                    match.home_score,
                    match.away_score,
                    is_doubled=is_doubled,
                )
                conn.execute(
                    """
                    UPDATE predictions
                    SET home_score = ?, away_score = ?, chat_id = 0, updated_at = ?,
                        points = ?, is_doubled = ?
                    WHERE id = ?
                    """,
                    (home_score, away_score, now, points, doubled_int, keep_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE predictions
                    SET home_score = ?, away_score = ?, chat_id = 0, updated_at = ?,
                        points = NULL, is_doubled = ?
                    WHERE id = ?
                    """,
                    (home_score, away_score, now, doubled_int, keep_id),
                )
        else:
            cursor = conn.execute(
                """
                INSERT INTO predictions (
                    user_id, match_id, chat_id, home_score, away_score,
                    created_at, updated_at, is_doubled
                )
                VALUES (?, ?, 0, ?, ?, ?, ?, ?)
                """,
                (user_id, match_id, home_score, away_score, now, now, doubled_int),
            )
            keep_id = cursor.lastrowid
            if match.home_score is not None and match.away_score is not None:
                points = _score_prediction(
                    home_score,
                    away_score,
                    match.home_score,
                    match.away_score,
                    is_doubled=is_doubled,
                )
                conn.execute(
                    "UPDATE predictions SET points = ? WHERE id = ?",
                    (points, keep_id),
                )

        row = conn.execute(
            "SELECT * FROM predictions WHERE id = ?",
            (keep_id,),
        ).fetchone()
    clear_prediction_draft(user_id)
    prediction = _row_to_prediction(row)
    link_prediction_to_active_group(user_id)
    try:
        with get_db() as conn:
            user_row = conn.execute(
                "SELECT telegram_id, username, display_name FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        if user_row:
            from prediction_persistence import append_prediction_archive, update_highwater_mark

            append_prediction_archive(
                telegram_id=int(user_row["telegram_id"]),
                username=user_row["username"],
                display_name=user_row["display_name"],
                match_id=match_id,
                home_score=home_score,
                away_score=away_score,
                points=prediction.points,
            )
            update_highwater_mark()
            try:
                from remote_prediction_backup import push_remote_backup

                push_remote_backup()
            except Exception:
                pass
    except Exception as exc:
        logger.warning("Prediction archive write failed: %s", exc)
    return prediction, was_update


def link_prediction_to_active_group(user_id: int, chat_id: int | None = None) -> None:
    """Register the user in their group so predictions count on the group leaderboard."""
    if chat_id:
        if is_group_member(chat_id, user_id):
            set_user_active_group(user_id, chat_id)
        return

    active = get_user_active_group(user_id)
    if active:
        return

    groups = get_user_group_chat_ids(user_id)
    if len(groups) == 1:
        set_user_active_group(user_id, groups[0])


def sync_predictors_to_group_members() -> int:
    """Backfill group membership for users who have predictions but were not registered."""
    from group_standings import LEGACY_KM3NA_GROUP_CHAT_ID

    linked_users: set[int] = set()

    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT u.id, u.active_group_chat_id
            FROM users u
            INNER JOIN predictions p ON p.user_id = u.id
            WHERE u.active_group_chat_id IS NOT NULL
              AND u.active_group_chat_id != ?
            """,
            (LEGACY_KM3NA_GROUP_CHAT_ID,),
        ).fetchall()
    for row in rows:
        user_id = int(row["id"])
        register_group_member(int(row["active_group_chat_id"]), user_id)
        linked_users.add(user_id)

    with get_db() as conn:
        orphan_rows = conn.execute(
            """
            SELECT u.id
            FROM users u
            INNER JOIN predictions p ON p.user_id = u.id
            WHERE u.active_group_chat_id IS NULL
            GROUP BY u.id
            """
        ).fetchall()
    for row in orphan_rows:
        user_id = int(row["id"])
        groups = get_user_group_chat_ids(user_id)
        if len(groups) == 1:
            register_group_member(groups[0], user_id)
            linked_users.add(user_id)

    return len(linked_users)


def save_prediction_draft(
    user_id: int,
    match_id: int,
    pick: str,
    home_team: str,
    away_team: str,
) -> None:
    now = datetime.utcnow().isoformat()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO prediction_drafts (user_id, match_id, pick, home_team, away_team, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                match_id = excluded.match_id,
                pick = excluded.pick,
                home_team = excluded.home_team,
                away_team = excluded.away_team,
                updated_at = excluded.updated_at
            """,
            (user_id, match_id, pick, home_team, away_team, now),
        )


def get_prediction_draft(user_id: int) -> PredictionDraft | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM prediction_drafts WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    if not row:
        return None
    return PredictionDraft(
        user_id=row["user_id"],
        match_id=row["match_id"],
        pick=row["pick"],
        home_team=row["home_team"],
        away_team=row["away_team"],
    )


def clear_prediction_draft(user_id: int) -> None:
    with get_db() as conn:
        conn.execute("DELETE FROM prediction_drafts WHERE user_id = ?", (user_id,))


def user_has_prediction(user_id: int, match_id: int) -> bool:
    with get_db() as conn:
        row = conn.execute(
            "SELECT 1 FROM predictions WHERE user_id = ? AND match_id = ? LIMIT 1",
            (user_id, match_id),
        ).fetchone()
    return row is not None


def get_user_prediction(user_id: int, match_id: int) -> Prediction | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM predictions WHERE user_id = ? AND match_id = ? LIMIT 1",
            (user_id, match_id),
        ).fetchone()
    return _row_to_prediction(row) if row else None


def list_predictions_for_match(match_id: int) -> list[tuple[User, Prediction]]:
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT u.*, p.id AS p_id, p.user_id AS p_user_id, p.match_id AS p_match_id,
                   p.home_score AS p_home_score, p.away_score AS p_away_score,
                   p.points AS p_points, p.is_doubled AS p_is_doubled
            FROM predictions p
            INNER JOIN users u ON u.id = p.user_id
            WHERE p.match_id = ?
            ORDER BY u.display_name ASC
            """,
            (match_id,),
        ).fetchall()

    results: list[tuple[User, Prediction]] = []
    for row in rows:
        user = User(
            id=row["id"],
            telegram_id=row["telegram_id"],
            username=row["username"],
            display_name=row["display_name"],
        )
        prediction = Prediction(
            id=row["p_id"],
            user_id=row["p_user_id"],
            match_id=row["p_match_id"],
            home_score=row["p_home_score"],
            away_score=row["p_away_score"],
            points=row["p_points"],
            is_doubled=bool(_row_get(row, "p_is_doubled", 0)),
        )
        results.append((user, prediction))
    return results


# Catch-up window if the bot was down around kickoff (NOT a delay).
# Posts still fire on the first sync tick after kickoff <= now.
KICKOFF_POST_LOOKBACK_MINUTES = 24 * 60


def kickoff_predictions_posted(match_id: int) -> bool:
    with get_db() as conn:
        row = conn.execute(
            "SELECT 1 FROM kickoff_prediction_posts WHERE match_id = ? LIMIT 1",
            (match_id,),
        ).fetchone()
    return row is not None


def mark_kickoff_predictions_posted(match_id: int) -> None:
    now = datetime.utcnow().isoformat()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO kickoff_prediction_posts (match_id, posted_at)
            VALUES (?, ?)
            ON CONFLICT(match_id) DO NOTHING
            """,
            (match_id, now),
        )


def list_matches_ready_for_kickoff_prediction_post(
    *,
    now: datetime | None = None,
    lookback_minutes: int = KICKOFF_POST_LOOKBACK_MINUTES,
    require_predictions: bool = True,
) -> list[Match]:
    """Matches whose kickoff has just passed and still need a group post.

    Eligible as soon as ``kickoff <= now`` (checked about every minute). The
    lookback only covers brief downtime — older kickoffs are ignored so a
    restart does not dump yesterday's matches into the group.
    """
    from worldcup2026 import safe_kickoff_datetime

    check = now or datetime.utcnow()
    earliest = check - timedelta(minutes=lookback_minutes)
    due: list[tuple[datetime, Match]] = []
    for match in list_matches(open_only=False, limit=None):
        if kickoff_predictions_posted(match.id):
            continue
        kickoff = safe_kickoff_datetime(match.kickoff_at)
        if kickoff is None:
            continue
        if kickoff > check:
            continue
        if kickoff < earliest:
            continue
        if require_predictions and not list_predictions_for_match(match.id):
            continue
        due.append((kickoff, match))
    due.sort(key=lambda item: (item[0], item[1].id))
    return [match for _, match in due]


def get_user_predictions(user_id: int) -> list[tuple[Prediction, Match]]:
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT
                p.id AS p_id, p.user_id, p.match_id, p.home_score AS p_home,
                p.away_score AS p_away, p.points, p.is_doubled, p.created_at AS p_created,
                p.updated_at,
                m.id AS m_id, m.home_team, m.away_team, m.kickoff_at,
                m.home_score AS m_home, m.away_score AS m_away, m.is_open,
                m.predictions_override, m.created_at AS m_created
            FROM predictions p
            LEFT JOIN matches m ON m.id = p.match_id
            WHERE p.user_id = ?
            ORDER BY COALESCE(m.kickoff_at, p.updated_at) ASC, p.match_id ASC
            """,
            (user_id,),
        ).fetchall()

    results: list[tuple[Prediction, Match]] = []
    for row in rows:
        prediction = Prediction(
            id=row["p_id"],
            user_id=row["user_id"],
            match_id=row["match_id"],
            home_score=row["p_home"],
            away_score=row["p_away"],
            points=row["points"],
            is_doubled=bool(row["is_doubled"] or 0),
        )
        if row["m_id"] is not None:
            match = Match(
                id=row["m_id"],
                home_team=row["home_team"],
                away_team=row["away_team"],
                kickoff_at=row["kickoff_at"],
                home_score=row["m_home"],
                away_score=row["m_away"],
                is_open=bool(row["is_open"]),
                predictions_override=bool(row["predictions_override"] or 0),
            )
        else:
            match = Match(
                id=row["match_id"],
                home_team="?",
                away_team="?",
                kickoff_at=None,
                home_score=None,
                away_score=None,
                is_open=False,
            )
        results.append((prediction, match))
    return results


def register_group_member(chat_id: int, user_id: int) -> None:
    now = datetime.utcnow().isoformat()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO group_members (chat_id, user_id, joined_at)
            VALUES (?, ?, ?)
            ON CONFLICT(chat_id, user_id) DO UPDATE SET joined_at = excluded.joined_at
            """,
            (chat_id, user_id, now),
        )


def is_group_member(chat_id: int, user_id: int) -> bool:
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT 1 FROM group_members
            WHERE chat_id = ? AND user_id = ?
            LIMIT 1
            """,
            (chat_id, user_id),
        ).fetchone()
    return row is not None


def clear_user_active_group(user_id: int) -> None:
    with get_db() as conn:
        conn.execute(
            "UPDATE users SET active_group_chat_id = NULL WHERE id = ?",
            (user_id,),
        )


def unregister_group_member(chat_id: int, user_id: int) -> None:
    with get_db() as conn:
        conn.execute(
            "DELETE FROM group_members WHERE chat_id = ? AND user_id = ?",
            (chat_id, user_id),
        )
        conn.execute(
            """
            UPDATE users SET active_group_chat_id = NULL
            WHERE id = ? AND active_group_chat_id = ?
            """,
            (user_id, chat_id),
        )


def ensure_auto_point_user() -> User:
    """Ensure @M2usab exists in users table for auto base points."""
    from config import M2USAB_TELEGRAM_ID, M2USAB_USERNAME

    user = get_user_by_telegram_id(M2USAB_TELEGRAM_ID)
    if user:
        return user
    return upsert_user(M2USAB_TELEGRAM_ID, M2USAB_USERNAME, "M2usab")


def ensure_auto_users_in_configured_groups() -> int:
    """Register auto-point users in groups configured via env chat IDs."""
    from config import configured_group_chat_ids

    chat_ids = configured_group_chat_ids()
    if not chat_ids:
        return 0

    user = ensure_auto_point_user()
    for chat_id in chat_ids:
        register_group_member(chat_id, user.id)
    return len(chat_ids)


def refresh_group_auto_points(chat_id: int) -> None:
    """Leaderboard hook — manual points are admin-set only."""
    return


def apply_auto_group_points(chat_id: int, user_id: int) -> bool:
    """Set configured auto base points (global — same in all groups)."""
    from group_auto_points import auto_group_points_for_user

    if get_group_manual_points(GLOBAL_MANUAL_POINTS_CHAT_ID, user_id) is not None:
        return False

    with get_db() as conn:
        row = conn.execute(
            "SELECT telegram_id, username FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    if not row:
        return False

    points = auto_group_points_for_user(
        telegram_id=int(row["telegram_id"]),
        username=row["username"],
    )
    if points is None:
        return False

    set_global_manual_points(user_id, points)
    return True


def sync_auto_group_points() -> int:
    """Register configured auto-point users in groups — does not set manual points."""
    return ensure_auto_users_in_configured_groups()


def clear_legacy_km3na_manual_points() -> int:
    """Remove @M2usab leftover K m3na manual base (27) — predictions unchanged."""
    from config import M2USAB_TELEGRAM_ID

    user = get_user_by_telegram_id(M2USAB_TELEGRAM_ID)
    if not user:
        return 0
    pts = get_group_manual_points(GLOBAL_MANUAL_POINTS_CHAT_ID, user.id)
    if pts not in (27, 24):
        return 0
    with get_db() as conn:
        conn.execute(
            """
            DELETE FROM group_manual_points
            WHERE chat_id = ? AND user_id = ?
            """,
            (GLOBAL_MANUAL_POINTS_CHAT_ID, user.id),
        )
    logger.info("Cleared legacy manual points for @M2usab (was %s)", pts)
    return 1


def get_user_group_chat_ids(user_id: int) -> list[int]:
    from group_standings import LEGACY_KM3NA_GROUP_CHAT_ID

    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT chat_id FROM group_members
            WHERE user_id = ?
            ORDER BY joined_at DESC
            """,
            (user_id,),
        ).fetchall()
    return [
        int(row["chat_id"])
        for row in rows
        if int(row["chat_id"]) != LEGACY_KM3NA_GROUP_CHAT_ID
    ]


def get_leaderboard(
    limit: int = 20, group_chat_id: int | None = None
) -> list[LeaderboardEntry]:
    effective_group = resolve_leaderboard_group_chat_id(group_chat_id)
    if effective_group is not None:
        refresh_group_auto_points(effective_group)
        sync_predictors_to_group_members()
    refresh_finished_match_scores()
    sql, params = _leaderboard_sql(effective_group)
    with get_db() as conn:
        rows = conn.execute(f"{sql} LIMIT ?", (*params, limit)).fetchall()
    return [_row_to_leaderboard_entry(row, index) for index, row in enumerate(rows, start=1)]


def get_user_leaderboard_entry(
    telegram_id: int, group_chat_id: int | None = None
) -> LeaderboardEntry | None:
    effective_group = resolve_leaderboard_group_chat_id(group_chat_id)
    if effective_group is not None:
        refresh_group_auto_points(effective_group)
        sync_predictors_to_group_members()
    refresh_finished_match_scores()
    sql, params = _leaderboard_sql(effective_group)
    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()

    for index, row in enumerate(rows, start=1):
        if row["telegram_id"] == telegram_id:
            return _row_to_leaderboard_entry(row, index)
    return None


def count_leaderboard_participants(group_chat_id: int | None = None) -> int:
    effective_group = resolve_leaderboard_group_chat_id(group_chat_id)
    sql, params = _leaderboard_sql(effective_group)
    with get_db() as conn:
        return int(
            conn.execute(
                f"SELECT COUNT(*) FROM ({sql})",
                params,
            ).fetchone()[0]
        )


def clear_users_and_groups_data() -> dict[str, int]:
    """Delete all users, groups, predictions, and manual points. Keeps matches."""
    return _wipe_bot_tables(include_matches=False)


def reset_all_bot_data() -> dict[str, int]:
    """Delete users, groups, predictions, matches, and export records."""
    return _wipe_bot_tables(include_matches=True)


def reset_to_league_season() -> dict[str, int | str]:
    """Clear scores/predictions/matches and seed the seven-club league. Keeps users."""
    try:
        from prediction_backup import backup_predictions
        from prediction_persistence import backup_database_file

        backup_predictions(force=True)
        backup_database_file()
    except Exception as exc:
        logger.warning("Pre-season reset backup skipped: %s", exc)

    removed: dict[str, int] = {}
    with get_db() as conn:
        for table in ("prediction_drafts", "predictions", "matches"):
            removed[table] = int(
                conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            )
        conn.execute("DELETE FROM prediction_drafts")
        conn.execute("DELETE FROM predictions")
        conn.execute("DELETE FROM matches")
        conn.execute("DELETE FROM group_manual_points")

    points = reset_all_user_points()
    seed = seed_league_season_matches()
    backfill_match_kickoff_times()
    sync_match_open_flags()
    sync_predictors_to_group_members()
    logger.warning(
        "League season reset: %d predictions cleared, %d matches seeded",
        removed.get("predictions", 0),
        seed["added"],
    )
    return {
        "predictions_cleared": removed.get("predictions", 0),
        "matches_cleared": removed.get("matches", 0),
        "users_zeroed": points.get("users_zeroed", 0),
        "seeded": seed["added"],
        "skipped": seed["skipped"],
        "closed": seed["closed"],
    }


def factory_reset_to_fresh_launch() -> dict[str, int | str]:
    """Reset to first-launch state: empty users, fresh matches, no recovery/import."""
    removed = _wipe_bot_tables(include_matches=True)
    try:
        from prediction_persistence import mark_factory_reset_pending

        mark_factory_reset_pending()
    except Exception as exc:
        logger.warning("Could not mark factory reset: %s", exc)

    seed = seed_league_season_matches()
    backfill_match_kickoff_times()
    sync_match_open_flags()
    return {
        **removed,
        "seeded": seed["added"],
    }


def _wipe_bot_tables(*, include_matches: bool) -> dict[str, int]:
    try:
        from prediction_backup import backup_predictions
        from prediction_persistence import backup_database_file

        backup_predictions(force=True)
        backup_database_file()
    except Exception as exc:
        logger.warning("Pre-reset backup skipped: %s", exc)

    tables = [
        "prediction_drafts",
        "predictions",
        "group_manual_points",
        "group_members",
        "prediction_exports",
        "users",
    ]
    if include_matches:
        tables.append("matches")

    removed: dict[str, int] = {}
    with get_db() as conn:
        for table in tables:
            try:
                removed[table] = int(
                    conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                )
            except sqlite3.OperationalError:
                removed[table] = 0
        conn.execute("DELETE FROM prediction_drafts")
        conn.execute("DELETE FROM predictions")
        conn.execute("DELETE FROM group_manual_points")
        conn.execute("DELETE FROM group_members")
        try:
            conn.execute("DELETE FROM prediction_exports")
        except sqlite3.OperationalError:
            pass
        conn.execute("DELETE FROM users")
        if include_matches:
            conn.execute("DELETE FROM matches")

    logger.warning(
        "Bot data reset (matches=%s): %d users, %d predictions, %d matches",
        include_matches,
        removed.get("users", 0),
        removed.get("predictions", 0),
        removed.get("matches", 0),
    )
    return removed


def _row_to_user(row: sqlite3.Row) -> User:
    return User(
        id=row["id"],
        telegram_id=row["telegram_id"],
        username=row["username"],
        display_name=row["display_name"],
    )


def _row_to_match(row: sqlite3.Row) -> Match:
    return Match(
        id=row["id"],
        home_team=row["home_team"],
        away_team=row["away_team"],
        kickoff_at=row["kickoff_at"],
        home_score=row["home_score"],
        away_score=row["away_score"],
        is_open=bool(row["is_open"]),
        predictions_override=bool(_row_get(row, "predictions_override", 0)),
    )


def _row_to_prediction(row: sqlite3.Row) -> Prediction:
    return Prediction(
        id=row["id"],
        user_id=row["user_id"],
        match_id=row["match_id"],
        home_score=row["home_score"],
        away_score=row["away_score"],
        points=row["points"],
        is_doubled=bool(_row_get(row, "is_doubled", 0)),
    )

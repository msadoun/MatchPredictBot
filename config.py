import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
ADMIN_USER_IDS = {
    int(uid.strip())
    for uid in os.getenv("ADMIN_USER_IDS", "").split(",")
    if uid.strip().isdigit()
}
def _default_database_path() -> Path:
    """Prefer the Railway volume mount when present so redeploys keep scores."""
    railway_data = Path("/app/data")
    if railway_data.is_dir():
        return railway_data / "bot.db"
    return Path("data/bot.db")


DATABASE_PATH = Path(os.getenv("DATABASE_PATH") or _default_database_path())

# Optional: survives Railway redeploys when mounted volume is missing
REMOTE_PREDICTION_BACKUP_URL = os.getenv("REMOTE_PREDICTION_BACKUP_URL", "").strip()
REMOTE_PREDICTION_BACKUP_TOKEN = os.getenv("REMOTE_PREDICTION_BACKUP_TOKEN", "").strip()

# Optional: Telegram chat ID for https://t.me/alkoram3na (used if @username lookup fails)
ALKORAM3NA_GROUP_CHAT_ID = os.getenv("ALKORAM3NA_GROUP_CHAT_ID", "").strip()

# Auto leaderboard points for @M2usab in any group (does not change predictions)
M2USAB_TELEGRAM_ID = int(os.getenv("M2USAB_TELEGRAM_ID", "10140530"))
M2USAB_USERNAME = os.getenv("M2USAB_USERNAME", "M2usab").strip().lstrip("@").lower()
M2USAB_AUTO_GROUP_POINTS = int(os.getenv("M2USAB_AUTO_GROUP_POINTS", "0"))


def configured_group_chat_ids() -> list[int]:
    ids: list[int] = []
    if ALKORAM3NA_GROUP_CHAT_ID.lstrip("-").isdigit():
        ids.append(int(ALKORAM3NA_GROUP_CHAT_ID))
    return ids


def primary_group_chat_id() -> int | None:
    """Configured alkora group, or None when unset."""
    ids = configured_group_chat_ids()
    return ids[0] if ids else None

_DEFAULT_PREDICTION_BACKFILLS = ""
_raw_backfills = os.getenv("PREDICTION_BACKFILLS")
if _raw_backfills is None:
    PREDICTION_BACKFILLS = _DEFAULT_PREDICTION_BACKFILLS
else:
    PREDICTION_BACKFILLS = _raw_backfills.strip()

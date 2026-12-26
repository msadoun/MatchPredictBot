"""Send prediction backups to admins via Telegram — survives server redeploys."""

import gzip
import io
import logging
from datetime import datetime

from telegram import Bot

from config import ADMIN_USER_IDS

logger = logging.getLogger(__name__)


async def send_backup_to_admins(bot: Bot, *, force: bool = False) -> bool:
    """Upload the latest compressed predictions backup to admins when it changes."""
    if not ADMIN_USER_IDS:
        return False

    import backup_delivery
    from prediction_backup import compact_json, count_predictions, export_predictions_payload

    count = count_predictions()
    if count == 0:
        return False

    payload = export_predictions_payload()
    value = backup_delivery.fingerprint(payload["predictions"])
    recipients = [
        admin_id
        for admin_id in ADMIN_USER_IDS
        if force or not backup_delivery.was_delivered(f"telegram:{admin_id}", value)
    ]
    if not recipients:
        return False

    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    data = gzip.compress(compact_json(payload), compresslevel=6, mtime=0)
    sent_any = False

    for admin_id in recipients:
        bio = io.BytesIO(data)
        bio.name = f"predictions_{stamp}.json.gz"
        try:
            await bot.send_document(
                chat_id=admin_id,
                document=bio,
                caption=f"نسخة احتياطية: {count} توقع",
            )
            backup_delivery.mark_delivered(f"telegram:{admin_id}", value)
            sent_any = True
        except Exception as exc:
            logger.warning("Telegram backup to admin %s failed: %s", admin_id, exc)

    if sent_any:
        logger.info("Sent Telegram backup (%d predictions) to admins", count)
    return sent_any

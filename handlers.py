from datetime import datetime
import asyncio
import logging
import re
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardRemove, Update
from telegram.ext import ContextTypes

import database as db
from config import ADMIN_USER_IDS, ALKORAM3NA_GROUP_CHAT_ID
import messages as msg
from group_standings import (
    ALKORAM3NA_GROUP_USERNAME,
    GROUP_TITLE_HINTS,
    PREDEFINED_GROUP_STANDINGS,
    group_display_name,
)
from user_messaging import edit_or_send_user, is_group_chat, reply_to_user, send_chunked_user_text, SAFE_TEXT_CHUNK

import prediction_reports as reports
from user_broadcast import (
    broadcast_image,
    broadcast_message,
    copy_caption_for_command,
    image_source_message,
    send_user_image,
    send_user_message,
    split_bot_command,
)

logger = logging.getLogger(__name__)


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_USER_IDS


BOT_USERNAME = "FTM3naBot"


def main_menu_keyboard(*, show_admin: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(msg.BTN_MATCHES, callback_data="menu:matches"),
            InlineKeyboardButton(msg.BTN_PREDICT, callback_data="menu:predict"),
        ],
        [
            InlineKeyboardButton(msg.BTN_MY_PREDICTIONS, callback_data="menu:mypredictions"),
            InlineKeyboardButton(msg.BTN_LEADERBOARD, callback_data="menu:leaderboard"),
        ],
        [
            InlineKeyboardButton(msg.BTN_CANCEL, callback_data="menu:cancel"),
            InlineKeyboardButton(msg.BTN_HELP, callback_data="menu:help"),
        ],
    ]
    if show_admin:
        rows.append(
            [
                InlineKeyboardButton(
                    msg.BTN_ADMIN_PREDICTIONS,
                    callback_data="menu:adminpredictions",
                )
            ]
        )
    return InlineKeyboardMarkup(rows)


def _main_menu_back_row() -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(msg.BTN_BACK_MENU, callback_data="menu:main")]


def _match_picker_back_row() -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(msg.BTN_BACK_MATCHES, callback_data="pred:back:matches")]


def _winner_back_row(match_id: int) -> list[InlineKeyboardButton]:
    return [
        InlineKeyboardButton(
            msg.BTN_BACK_WINNER, callback_data=f"pred:back:winner:{match_id}"
        )
    ]


def _main_menu_back_markup() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([_main_menu_back_row()])


def _prepend_main_menu_back(markup: InlineKeyboardMarkup | None) -> InlineKeyboardMarkup:
    rows = [list(row) for row in markup.inline_keyboard] if markup else []
    if any(btn.callback_data == "menu:main" for row in rows for btn in row):
        return markup if markup else _main_menu_back_markup()
    return InlineKeyboardMarkup([_main_menu_back_row()] + rows)


def _append_main_menu_back(markup: InlineKeyboardMarkup | None) -> InlineKeyboardMarkup:
    return _prepend_main_menu_back(markup)


def _ensure_back_button(
    text: str,
    reply_markup: InlineKeyboardMarkup | None,
    *,
    skip: bool = False,
) -> InlineKeyboardMarkup | None:
    if skip or text.strip() == msg.START_TEXT.strip():
        return reply_markup
    if reply_markup is not None and not isinstance(reply_markup, InlineKeyboardMarkup):
        return reply_markup
    return _prepend_main_menu_back(reply_markup)


async def _clear_reply_keyboard(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    if is_group_chat(update):
        return
    chat = update.effective_chat
    if not chat:
        return
    try:
        removal = await context.bot.send_message(
            chat.id, "\u200b", reply_markup=ReplyKeyboardRemove()
        )
        await removal.delete()
    except Exception:
        pass


async def _show_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    participant = None
    if user:
        participant = db.get_user_by_telegram_id(user.id)
    show_admin = is_admin(user.id) if user else False
    _clear_prediction_state(context, participant.id if participant else None)
    await _clear_reply_keyboard(update, context)
    await user_response(
        update,
        context,
        msg.START_TEXT,
        reply_markup=main_menu_keyboard(show_admin=show_admin),
        skip_back_button=True,
        bot_username=BOT_USERNAME,
    )


async def menu_screen_response(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    *,
    drop_reply_keyboard: bool = False,
) -> bool:
    """Reply or edit with a back-to-main-menu button (menu flows)."""
    return await user_response(
        update,
        context,
        text,
        reply_markup=reply_markup,
        bot_username=BOT_USERNAME,
        drop_reply_keyboard=drop_reply_keyboard,
    )


RANK_MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}


def format_leaderboard_text(
    entries: list[db.LeaderboardEntry],
    *,
    viewer_entry: db.LeaderboardEntry | None = None,
    total_participants: int = 0,
    group_chat: bool = False,
    group_name: str | None = None,
) -> str:
    if group_name:
        title = msg.LEADERBOARD_TITLE_GROUP_NAMED.format(group=group_name)
    elif group_chat:
        title = msg.LEADERBOARD_TITLE_GROUP
    else:
        title = msg.LEADERBOARD_TITLE
    lines = [title]

    if not entries:
        lines.append(msg.LEADERBOARD_EMPTY)
        if viewer_entry:
            lines.append(
                msg.YOUR_RANK.format(
                    rank=viewer_entry.rank, points=viewer_entry.total_points
                )
            )
        return "\n".join(lines)

    for entry in entries:
        medal = RANK_MEDALS.get(entry.rank, f"{entry.rank}.")
        name = entry.display_name
        if entry.username:
            name += f" (@{entry.username})"
        lines.append(
            msg.LEADERBOARD_ROW.format(
                medal=medal, name=name, points=entry.total_points
            )
        )

    if total_participants > len(entries):
        lines.append(
            msg.LEADERBOARD_TOP_N.format(shown=len(entries), total=total_participants)
        )

    if viewer_entry:
        lines.append(
            msg.YOUR_RANK.format(
                rank=viewer_entry.rank, points=viewer_entry.total_points
            )
        )

    return "\n".join(lines)


async def _resolve_group_display_name(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
) -> str | None:
    telegram_title: str | None = None
    try:
        chat = await context.bot.get_chat(chat_id)
        telegram_title = chat.title
    except Exception:
        pass
    return group_display_name(chat_id, telegram_title=telegram_title)


async def send_leaderboard(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    viewer_telegram_id: int | None = None,
    *,
    group_chat_id: int | None = None,
) -> None:
    effective_group = db.resolve_leaderboard_group_chat_id(group_chat_id)
    is_group_scope = effective_group is not None
    group_name: str | None = None
    if is_group_scope:
        group_name = await _resolve_group_display_name(context, effective_group)

    entries = db.get_leaderboard(limit=15, group_chat_id=group_chat_id)
    total = db.count_leaderboard_participants(group_chat_id=group_chat_id)
    viewer_entry = (
        db.get_user_leaderboard_entry(
            viewer_telegram_id,
            group_chat_id=group_chat_id,
        )
        if viewer_telegram_id
        else None
    )
    text = format_leaderboard_text(
        entries,
        viewer_entry=viewer_entry,
        total_participants=total,
        group_chat=is_group_scope,
        group_name=group_name,
    )

    markup = None
    if not is_group_chat(update) and viewer_telegram_id:
        participant = db.get_user_by_telegram_id(viewer_telegram_id)
        if participant and db.get_user_group_chat_ids(participant.id):
            markup = InlineKeyboardMarkup(
                [[InlineKeyboardButton(msg.BTN_SWITCH_GROUP, callback_data="lb:pick")]]
            )
    markup = _append_main_menu_back(markup)

    await user_response(
        update,
        context,
        text,
        reply_markup=markup,
        bot_username=BOT_USERNAME,
    )


def _resolve_leaderboard_group(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    participant: db.User | None,
) -> tuple[int | None, bool]:
    """Return (group_chat_id or None for private, need_group_picker)."""
    if is_group_chat(update) and update.effective_chat:
        chat_id = update.effective_chat.id
        context.user_data["leaderboard_group_chat_id"] = chat_id
        return chat_id, False

    if not participant:
        return None, False

    stored = context.user_data.get("leaderboard_group_chat_id")
    if stored:
        chat_id = int(stored)
        if chat_id in db.get_user_group_chat_ids(participant.id):
            return chat_id, False
        context.user_data.pop("leaderboard_group_chat_id", None)

    active = db.get_user_active_group(participant.id)
    if active:
        context.user_data["leaderboard_group_chat_id"] = active
        return active, False

    groups = db.get_user_group_chat_ids(participant.id)
    if len(groups) == 1:
        context.user_data["leaderboard_group_chat_id"] = groups[0]
        return groups[0], False
    if len(groups) > 1:
        return None, True

    return None, False


async def _group_picker_keyboard(
    context: ContextTypes.DEFAULT_TYPE,
    group_chat_ids: list[int],
    *,
    active_chat_id: int | None,
    select_callback: str,
) -> InlineKeyboardMarkup | None:
    group_rows = []
    for chat_id in group_chat_ids:
        label = await _resolve_group_display_name(context, chat_id)
        if not label:
            continue
        if chat_id == active_chat_id:
            label = f"✓ {label}"
        group_rows.append(
            [InlineKeyboardButton(label, callback_data=f"{select_callback}:{chat_id}")]
        )
    if not group_rows:
        return None
    group_rows.append(
        [InlineKeyboardButton(msg.BTN_BACK_LEADERBOARD, callback_data="lb:back")]
    )
    group_rows.append(_main_menu_back_row())
    return InlineKeyboardMarkup(group_rows)


async def _show_group_leaderboard_picker(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    participant: db.User,
) -> None:
    groups = db.get_user_group_chat_ids(participant.id)
    if not groups:
        await menu_screen_response(update, context, msg.LEADERBOARD_PRIVATE_ONLY)
        return
    active = db.get_user_active_group(participant.id) or groups[0]
    keyboard = await _group_picker_keyboard(
        context,
        groups,
        active_chat_id=active,
        select_callback="lb:group",
    )
    if keyboard is None:
        await menu_screen_response(update, context, msg.LEADERBOARD_PRIVATE_ONLY)
        return
    await user_response(
        update,
        context,
        msg.CHOOSE_GROUP_LEADERBOARD,
        reply_markup=keyboard,
    )


def _set_active_group(
    participant: db.User,
    chat_id: int,
    context: ContextTypes.DEFAULT_TYPE,
) -> bool:
    groups = db.get_user_group_chat_ids(participant.id)
    if chat_id not in groups:
        return False
    context.user_data["leaderboard_group_chat_id"] = chat_id
    db.set_user_active_group(participant.id, chat_id)
    return True


async def leaderboard_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    query = update.callback_query
    if not query or not query.data:
        return

    await query.answer()
    parts = query.data.split(":")
    if len(parts) < 2 or parts[0] != "lb":
        return

    if parts[1] == "pick":
        user = update.effective_user
        if not user:
            return
        participant = db.get_user_by_telegram_id(user.id)
        if not participant:
            return
        await _show_group_leaderboard_picker(update, context, participant)
        return

    if parts[1] == "back":
        user = update.effective_user
        if not user:
            return
        participant = db.get_user_by_telegram_id(user.id)
        if not participant:
            return
        group_chat_id = (
            context.user_data.get("leaderboard_group_chat_id")
            or db.get_user_active_group(participant.id)
        )
        groups = db.get_user_group_chat_ids(participant.id)
        if group_chat_id and int(group_chat_id) in groups:
            group_chat_id = int(group_chat_id)
        elif groups:
            group_chat_id = groups[0]
        else:
            group_chat_id = None
        await send_leaderboard(
            update,
            context,
            viewer_telegram_id=user.id,
            group_chat_id=group_chat_id,
        )
        return

    user = update.effective_user
    if not user:
        return

    participant = db.get_user_by_telegram_id(user.id)
    if not participant:
        return

    if parts[1] == "group":
        try:
            chat_id = int(parts[2])
        except (ValueError, IndexError):
            return
        if not _set_active_group(participant, chat_id, context):
            return
        await send_leaderboard(
            update,
            context,
            viewer_telegram_id=user.id,
            group_chat_id=chat_id,
        )


async def user_response(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
    reply_markup=None,
    *,
    bot_username: str = BOT_USERNAME,
    drop_reply_keyboard: bool = False,
    skip_back_button: bool = False,
) -> bool:
    if isinstance(reply_markup, InlineKeyboardMarkup) or reply_markup is None:
        reply_markup = _ensure_back_button(
            text, reply_markup, skip=skip_back_button
        )
    if len(text) > SAFE_TEXT_CHUNK:
        return await send_chunked_user_text(
            update,
            context,
            text,
            reply_markup,
            bot_username=bot_username,
            prefer_edit=bool(update.callback_query and not is_group_chat(update)),
        )
    if update.callback_query and not is_group_chat(update):
        return await edit_or_send_user(
            update, context, text, reply_markup, bot_username=bot_username
        )
    return await reply_to_user(
        update,
        context,
        text,
        reply_markup=reply_markup,
        bot_username=bot_username,
        drop_reply_keyboard=drop_reply_keyboard,
    )


async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return

    await query.answer()
    action = query.data.split(":", 1)[1] if ":" in query.data else ""
    context.args = None

    try:
        if action == "matches":
            await matches_command(update, context)
        elif action == "predict":
            await predict_command(update, context)
        elif action == "cancel":
            await predict_cancel_command(update, context)
        elif action == "mypredictions":
            await my_predictions_command(update, context)
        elif action == "leaderboard":
            await leaderboard_command(update, context)
        elif action == "help":
            await start_command(update, context)
        elif action == "main":
            await _show_main_menu(update, context)
        elif action == "adminpredictions":
            await admin_predictions_command(update, context)
    except Exception:
        logger.exception("menu_callback failed for action=%s", action)
        await reply_to_user(
            update,
            context,
            "حدث خطأ. جرّب /start ثم اضغط الزر مرة أخرى.",
            bot_username=BOT_USERNAME,
        )


def _display_teams(match: db.Match) -> tuple[str, str]:
    from knockout_teams import resolve_match_display_teams

    return resolve_match_display_teams(match)


def format_match(
    match: db.Match,
    *,
    display_teams: tuple[str, str] | None = None,
) -> str:
    if display_teams is None:
        from knockout_teams import resolve_match_display_teams

        home, away = resolve_match_display_teams(match)
    else:
        home, away = display_teams
    status = msg.STATUS_OPEN if db.match_accepts_predictions(match) else msg.STATUS_CLOSED
    line = f"#{match.id} {home} {msg.VS} {away} ({status})"
    if match.kickoff_at:
        line += f"\n   {msg.KICKOFF}: {match.kickoff_at}"
    if match.home_score is not None and match.away_score is not None:
        line += f"\n   {msg.RESULT}: {match.home_score}-{match.away_score}"
    return line


def _format_match_lines(matches: list[db.Match]) -> list[str]:
    from knockout_teams import resolved_knockout_display_map

    if not matches:
        return []
    display_map = resolved_knockout_display_map(matches)
    return [
        format_match(
            match,
            display_teams=display_map.get(match.id, (match.home_team, match.away_team)),
        )
        for match in matches
    ]


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user:
        return

    display_name = user.full_name or user.username or str(user.id)
    participant = db.upsert_user(user.id, user.username, display_name)
    _track_group_member(update, participant)

    await _clear_reply_keyboard(update, context)
    # Deep link from group reminder button: t.me/Bot?start=predict
    start_arg = ""
    if context.args:
        start_arg = (context.args[0] or "").strip().lower()
    if start_arg == "predict":
        await predict_command(update, context)
        return

    await user_response(
        update,
        context,
        msg.START_TEXT,
        reply_markup=main_menu_keyboard(show_admin=is_admin(user.id)),
        skip_back_button=True,
        bot_username=BOT_USERNAME,
    )


async def group_welcome(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if not message or not context.bot:
        return

    bot_id = context.bot.id
    for member in message.new_chat_members:
        if member.id == bot_id:
            await update.message.reply_text(msg.GROUP_WELCOME)
            continue
        participant = db.upsert_user(
            member.id,
            member.username,
            member.full_name or member.username or str(member.id),
        )
        db.register_group_member(message.chat.id, participant.id)


async def group_member_left(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if not message or not message.left_chat_member:
        return
    user = message.left_chat_member
    if user.is_bot:
        return
    participant = db.get_user_by_telegram_id(user.id)
    if participant:
        db.unregister_group_member(message.chat.id, participant.id)


async def chat_member_updated(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_member = update.chat_member
    if not chat_member or not chat_member.new_chat_member:
        return

    user = chat_member.new_chat_member.user
    if not user or user.is_bot:
        return

    chat_id = chat_member.chat.id
    new_status = chat_member.new_chat_member.status
    if new_status in ("left", "kicked", "banned"):
        participant = db.get_user_by_telegram_id(user.id)
        if participant:
            db.unregister_group_member(chat_id, participant.id)
        return

    if new_status in ("member", "administrator", "creator"):
        participant = db.get_user_by_telegram_id(user.id)
        if not participant:
            participant = db.upsert_user(
                user.id,
                user.username,
                user.full_name or user.username or str(user.id),
            )
        db.register_group_member(chat_id, participant.id)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await start_command(update, context)


async def matches_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _ensure_participant(update)
    from fixture_sync import refresh_upcoming_fixtures

    await asyncio.to_thread(refresh_upcoming_fixtures)
    # Import finished ESPN scores so closed fixtures show results promptly.
    # Does not touch leaderboard scoring beyond writing match results.
    try:
        db.refresh_finished_match_scores()
    except Exception:
        logger.exception("refresh_finished_match_scores failed in matches_command")

    from worldcup2026 import current_match_day

    today = current_match_day()
    on_date = context.args[0] if context.args else today

    try:
        datetime.fromisoformat(on_date)
    except ValueError:
        await reply_to_user(
            update, context, msg.MATCHES_USAGE, bot_username=BOT_USERNAME
        )
        return

    if context.args:
        matches = db.list_predictable_matches(on_date=on_date, limit=25)
        total = db.count_matches(open_only=True, on_date=on_date)
        header = msg.OPEN_MATCHES_HEADER.format(date=on_date)
    elif db.is_league_season_loaded():
        matches = db.list_next_open_match_per_league_club()
        total = len(matches)
        header = msg.CHOOSE_MATCH_LEAGUE
    else:
        active_day, matches = db.list_active_day_predictable_matches(limit=25)
        if not active_day:
            matches = []
            total = 0
            header = ""
        else:
            on_date = active_day
            total = db.count_matches(open_only=True, on_date=on_date)
            header = msg.OPEN_MATCHES_HEADER.format(date=on_date)

    if not matches:
        await menu_screen_response(
            update,
            context,
            msg.NO_OPEN_MATCHES if not context.args else msg.NO_MATCHES_DATE.format(date=on_date),
        )
        return

    lines = [header] + _format_match_lines(matches)
    if total > len(matches):
        lines.append(msg.SHOWING_MATCHES.format(shown=len(matches), total=total))
    await menu_screen_response(update, context, "\n\n".join(lines))


def _track_group_member(update: Update, participant: db.User) -> None:
    if not is_group_chat(update):
        return
    chat = update.effective_chat
    if chat:
        db.set_user_active_group(participant.id, chat.id)


def _ensure_participant(update: Update) -> db.User | None:
    user = update.effective_user
    if not user:
        return None
    participant = db.get_user_by_telegram_id(user.id)
    if participant:
        _track_group_member(update, participant)
        return participant
    participant = db.upsert_user(
        user.id, user.username, user.full_name or user.username or str(user.id)
    )
    _track_group_member(update, participant)
    return participant


def _group_chat_id(update: Update) -> int:
    if is_group_chat(update) and update.effective_chat:
        return update.effective_chat.id
    return 0


def _clear_prediction_state(context: ContextTypes.DEFAULT_TYPE, user_id: int | None = None) -> None:
    for key in (
        "prediction_step",
        "prediction_match_id",
        "prediction_pick",
        "prediction_home_team",
        "prediction_away_team",
        "prediction_prompt_id",
        "pending_score_pair",
        "prediction_doubled",
        "double_session_edited",
    ):
        context.user_data.pop(key, None)
    if user_id is not None:
        db.clear_prediction_draft(user_id)


def _load_prediction_draft(
    context: ContextTypes.DEFAULT_TYPE, user_id: int
) -> bool:
    draft = db.get_prediction_draft(user_id)
    if not draft:
        return False
    context.user_data["prediction_step"] = "entering_score"
    context.user_data["prediction_match_id"] = draft.match_id
    context.user_data["prediction_pick"] = draft.pick
    context.user_data["prediction_home_team"] = draft.home_team
    context.user_data["prediction_away_team"] = draft.away_team
    _sync_double_from_db(context, user_id, draft.match_id)
    return True


def _sync_double_from_db(
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int | None,
    match_id: int,
) -> None:
    if user_id:
        existing = db.get_user_prediction(user_id, match_id)
        context.user_data["prediction_doubled"] = bool(
            existing and existing.is_doubled
        )
    else:
        context.user_data["prediction_doubled"] = False
    context.user_data.pop("double_session_edited", None)


def _set_double_session(
    context: ContextTypes.DEFAULT_TYPE,
    match_id: int,
    *,
    enabled: bool,
) -> None:
    context.user_data["prediction_match_id"] = match_id
    context.user_data["prediction_doubled"] = enabled
    context.user_data["double_session_edited"] = True


def _prediction_saved_keyboard(
    match_id: int | None = None,
    *,
    is_doubled: bool = False,
) -> InlineKeyboardMarkup:
    rows = [_main_menu_back_row()]
    if match_id and is_doubled:
        rows.append(
            [
                InlineKeyboardButton(
                    msg.BTN_DOUBLE_POINTS_OFF,
                    callback_data=f"pred:double:off:{match_id}",
                )
            ]
        )
    rows.append([InlineKeyboardButton(msg.BTN_PREDICT, callback_data="menu:predict")])
    return InlineKeyboardMarkup(rows)


async def _finalize_prediction(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    participant: db.User,
    match_id: int,
    home_score: int,
    away_score: int,
    *,
    allow_closed: bool = False,
) -> bool:
    home_team = ""
    away_team = ""
    match = db.get_match(match_id)
    if not match:
        await reply_to_user(
            update,
            context,
            msg.MATCH_NOT_FOUND.format(id=match_id),
            bot_username=BOT_USERNAME,
        )
        return False

    home_team, away_team = _display_teams(match)

    if not allow_closed and not db.match_accepts_predictions(match):
        _clear_prediction_state(context, participant.id)
        await reply_to_user(
            update, context, msg.MATCH_NO_LONGER_OPEN, bot_username=BOT_USERNAME
        )
        return False

    is_doubled = bool(context.user_data.get("prediction_doubled", False))
    try:
        prediction, was_update = db.save_prediction(
            participant.id,
            match_id,
            home_score,
            away_score,
            allow_closed=allow_closed,
            is_doubled=is_doubled,
        )
    except ValueError as exc:
        _clear_prediction_state(context, participant.id)
        error_key = str(exc)
        if error_key == "DOUBLE_LIMIT_REACHED":
            _, _, stage = db.double_points_remaining(participant.id, match_id)
            text = msg.DOUBLE_LIMIT_REACHED.format(stage=stage or "")
        elif error_key == "DOUBLE_NOT_KNOCKOUT":
            text = msg.DOUBLE_NOT_KNOCKOUT
        elif error_key == "DOUBLE_NOT_AVAILABLE_STAGE":
            text = msg.DOUBLE_NOT_AVAILABLE_STAGE
        else:
            text = msg.MATCH_NO_LONGER_OPEN
        await reply_to_user(update, context, text, bot_username=BOT_USERNAME)
        return False

    if not db.get_user_prediction(participant.id, match_id):
        await reply_to_user(
            update,
            context,
            msg.PREDICTION_SAVE_FAILED,
            bot_username=BOT_USERNAME,
        )
        return False

    lb_group = context.user_data.get("leaderboard_group_chat_id")
    if lb_group:
        db.link_prediction_to_active_group(participant.id, int(lb_group))
    else:
        db.link_prediction_to_active_group(participant.id)

    _clear_prediction_state(context, participant.id)
    if home_score == away_score:
        outcome = msg.DRAW
    elif home_score > away_score:
        outcome = home_team
    else:
        outcome = away_team

    template = msg.PREDICTION_UPDATED if was_update else msg.PREDICTION_SAVED
    saved_text = template.format(
        home=home_team,
        vs=msg.VS,
        away=away_team,
        outcome=outcome,
        score=f"{home_score}-{away_score}",
    )
    if is_doubled:
        saved_text += f"\n{msg.DOUBLE_SAVED_NOTE}"
    await user_response(
        update,
        context,
        saved_text,
        reply_markup=_prediction_saved_keyboard(match_id, is_doubled=is_doubled),
        skip_back_button=True,
        bot_username=BOT_USERNAME,
    )
    return True


def _parse_score_input(text: str) -> tuple[int, int] | None:
    cleaned = text.strip().replace(":", "-")
    match = re.match(r"^(\d+)\s*[-–]\s*(\d+)$", cleaned)
    if not match:
        return None
    home_score, away_score = int(match.group(1)), int(match.group(2))
    if home_score < 0 or away_score < 0:
        return None
    return home_score, away_score


def _scores_from_pick(
    pick: str, first: int, second: int
) -> tuple[int, int] | str:
    if pick == "draw":
        if first != second:
            return msg.DRAW_SCORES_MUST_EQUAL
        return first, second

    if first == second:
        return msg.UNEAQUAL_SCORES_FOR_WINNER

    high, low = max(first, second), min(first, second)
    if pick == "home":
        return high, low
    return low, high


def _double_points_hint(
    user_id: int | None,
    match_id: int,
    *,
    active: bool,
) -> str:
    if not user_id:
        return ""
    remaining, limit, stage = db.double_points_remaining(user_id, match_id)
    if not stage or limit <= 0:
        return ""
    lines = [
        msg.KNOCKOUT_DOUBLE_HINT.format(remaining=remaining, limit=limit, stage=stage)
    ]
    if active:
        lines.append(msg.DOUBLE_ACTIVE_HINT)
    return "\n\n" + "\n".join(lines)


def _double_toggle_visible(
    user_id: int | None,
    match_id: int,
    context: ContextTypes.DEFAULT_TYPE,
) -> bool:
    if not user_id:
        return False
    if context.user_data.get("prediction_doubled"):
        return True
    if db.prediction_is_doubled(user_id, match_id):
        return True
    return db.can_offer_double_points(user_id, match_id)


def _double_toggle_row(
    match_id: int,
    user_id: int | None,
    context: ContextTypes.DEFAULT_TYPE,
) -> list[InlineKeyboardButton] | None:
    if not _double_toggle_visible(user_id, match_id, context):
        return None
    doubled = bool(context.user_data.get("prediction_doubled", False))
    label = msg.BTN_DOUBLE_POINTS_OFF if doubled else msg.BTN_DOUBLE_POINTS
    return [
        InlineKeyboardButton(
            label, callback_data=f"pred:double:toggle:{match_id}"
        )
    ]


def _score_step_keyboard(
    match_id: int,
    user_id: int | None,
    context: ContextTypes.DEFAULT_TYPE,
) -> InlineKeyboardMarkup:
    rows = [
        _main_menu_back_row(),
        _match_picker_back_row(),
    ]
    double_row = _double_toggle_row(match_id, user_id, context)
    if double_row:
        rows.append(double_row)
    rows.append(_winner_back_row(match_id))
    return InlineKeyboardMarkup(rows)


async def _prompt_score_text(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    match: db.Match,
    pick: str,
) -> None:
    context.user_data["prediction_step"] = "entering_score"
    context.user_data["prediction_match_id"] = match.id
    context.user_data["prediction_pick"] = pick
    home_team, away_team = _display_teams(match)
    context.user_data["prediction_home_team"] = home_team
    context.user_data["prediction_away_team"] = away_team

    participant = _ensure_participant(update)
    user_id = participant.id if participant else None
    if participant:
        db.save_prediction_draft(
            participant.id,
            match.id,
            pick,
            home_team,
            away_team,
        )
    if not context.user_data.get("double_session_edited"):
        _sync_double_from_db(context, user_id, match.id)

    if pick == "draw":
        text = msg.PICK_DRAW_PROMPT.format(
            id=match.id,
            home=home_team,
            vs=msg.VS,
            away=away_team,
            draw=msg.DRAW,
        )
    else:
        winner = home_team if pick == "home" else away_team
        text = msg.PICK_WINNER_PROMPT.format(
            id=match.id,
            home=home_team,
            vs=msg.VS,
            away=away_team,
            winner=winner,
        )

    user_id = participant.id if participant else None
    text += _double_points_hint(
        user_id,
        match.id,
        active=bool(context.user_data.get("prediction_doubled", False)),
    )

    await edit_or_send_user(
        update,
        context,
        text,
        _score_step_keyboard(match.id, user_id, context),
        bot_username=BOT_USERNAME,
    )


def _winner_keyboard(
    match_id: int,
    home_team: str,
    away_team: str,
    user_id: int | None = None,
    context: ContextTypes.DEFAULT_TYPE | None = None,
) -> InlineKeyboardMarkup:
    rows = [
        _main_menu_back_row(),
        _match_picker_back_row(),
    ]
    if context is not None:
        double_row = _double_toggle_row(match_id, user_id, context)
        if double_row:
            rows.append(double_row)
    rows.extend(
        [
            [InlineKeyboardButton(home_team, callback_data=f"pred:pick:{match_id}:home")],
            [InlineKeyboardButton(msg.DRAW, callback_data=f"pred:pick:{match_id}:draw")],
            [InlineKeyboardButton(away_team, callback_data=f"pred:pick:{match_id}:away")],
        ]
    )
    return InlineKeyboardMarkup(rows)


def _truncate_button_label(label: str, max_len: int = 60) -> str:
    if len(label) <= max_len:
        return label
    return label[: max_len - 1] + "…"


def _match_picker_keyboard(
    matches: list[db.Match],
    user_id: int | None = None,
) -> InlineKeyboardMarkup:
    from knockout_teams import resolved_knockout_display_map

    open_matches = [m for m in matches if db.match_accepts_predictions(m)]
    display_map = resolved_knockout_display_map(open_matches) if open_matches else {}
    rows = [_main_menu_back_row()]
    for match in open_matches:
        prefix = ""
        if user_id and db.prediction_is_doubled(user_id, match.id):
            prefix = "⭐ "
        elif user_id and db.user_has_prediction(user_id, match.id):
            prefix = "✓ "
        home, away = display_map.get(match.id, (match.home_team, match.away_team))
        rows.append(
            [
                InlineKeyboardButton(
                    _truncate_button_label(f"{prefix}#{match.id} {home} {msg.VS} {away}"),
                    callback_data=f"pred:match:{match.id}",
                )
            ]
        )
    return InlineKeyboardMarkup(rows)


def _predictable_matches(limit: int = 25) -> tuple[list[db.Match], str]:
    if db.is_league_season_loaded():
        matches = db.list_next_open_match_per_league_club()
        if matches:
            return matches, msg.CHOOSE_MATCH_LEAGUE
        return [], msg.NO_OPEN_MATCHES

    match_day, matches = db.list_active_day_predictable_matches(limit=limit)
    if not match_day:
        return [], msg.NO_OPEN_MATCHES
    return matches, msg.CHOOSE_MATCH.format(date=match_day)


async def _show_match_picker(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    from fixture_sync import refresh_upcoming_fixtures

    await asyncio.to_thread(refresh_upcoming_fixtures)
    matches, prompt = _predictable_matches()
    participant = None
    user = update.effective_user
    if user:
        participant = db.get_user_by_telegram_id(user.id)
    user_db_id = participant.id if participant else None

    if not matches:
        text = msg.NO_OPEN_MATCHES
        markup = None
    else:
        text = f"{prompt}\n\n{msg.PREDICTION_ONCE_NOTE}"
        from knockout_doubles import match_knockout_stage

        if any(match_knockout_stage(m.kickoff_at) for m in matches):
            text += f"\n\n{msg.KNOCKOUT_DOUBLE_PICKER_HINT}"
        markup = _match_picker_keyboard(matches, user_id=user_db_id)

    await menu_screen_response(update, context, text, markup)


async def _prompt_winner_pick(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    match: db.Match,
) -> None:
    participant = _ensure_participant(update)
    user_id = participant.id if participant else None
    prior_match = context.user_data.get("prediction_match_id")
    context.user_data["prediction_match_id"] = match.id
    if context.user_data.get("double_session_edited") and prior_match == match.id:
        pass
    else:
        _sync_double_from_db(context, user_id, match.id)

    home_team, away_team = _display_teams(match)
    text = (
        msg.MATCH_HEADER.format(
            id=match.id, home=home_team, vs=msg.VS, away=away_team
        )
        + f"\n\n{msg.WHO_WINS}"
    )
    text += _double_points_hint(
        user_id,
        match.id,
        active=bool(context.user_data.get("prediction_doubled", False)),
    )
    keyboard = _winner_keyboard(
        match.id, home_team, away_team, user_id, context
    )
    if update.callback_query and not is_group_chat(update):
        await edit_or_send_user(
            update, context, text, keyboard, bot_username=BOT_USERNAME
        )
    else:
        await reply_to_user(
            update, context, text, keyboard, bot_username=BOT_USERNAME
        )


def _ensure_prediction_group_context(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    participant: db.User,
) -> None:
    """Keep active group in sync so prediction points appear on the group leaderboard."""
    group_chat_id = _group_chat_id(update)
    if group_chat_id:
        db.set_user_active_group(participant.id, group_chat_id)
        context.user_data["leaderboard_group_chat_id"] = group_chat_id
        return

    stored = context.user_data.get("leaderboard_group_chat_id")
    if stored:
        db.link_prediction_to_active_group(participant.id, int(stored))
        return

    active = db.get_user_active_group(participant.id)
    if active:
        context.user_data["leaderboard_group_chat_id"] = active
        db.link_prediction_to_active_group(participant.id, active)


async def predict_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user:
        return

    _ensure_participant(update)
    participant = db.get_user_by_telegram_id(user.id)
    if participant:
        _ensure_prediction_group_context(update, context, participant)
    _clear_prediction_state(context, participant.id if participant else None)
    group_chat_id = _group_chat_id(update)
    if group_chat_id and participant:
        db.set_user_active_group(participant.id, group_chat_id)
        context.user_data["leaderboard_group_chat_id"] = group_chat_id

    if context.args:
        try:
            match_id = int(context.args[0])
        except ValueError:
            await reply_to_user(
                update, context, msg.MATCH_ID_NOT_NUMBER, bot_username=BOT_USERNAME
            )
            return

        if len(context.args) >= 2 and participant:
            score_text = context.args[1] if len(context.args) == 2 else "-".join(
                context.args[1:]
            )
            parsed = _parse_score_input(score_text)
            if parsed is None:
                await reply_to_user(
                    update,
                    context,
                    f"{msg.INVALID_SCORE_FORMAT}\n{msg.PREDICT_USAGE}",
                    bot_username=BOT_USERNAME,
                )
                return
            match = db.get_match(match_id)
            if not match:
                await reply_to_user(
                    update,
                    context,
                    msg.MATCH_NOT_FOUND.format(id=match_id),
                    bot_username=BOT_USERNAME,
                )
                return
            if not db.match_accepts_predictions(match):
                await reply_to_user(
                    update,
                    context,
                    msg.MATCH_CLOSED.format(id=match_id),
                    bot_username=BOT_USERNAME,
                )
                return
            context.user_data["pending_score_pair"] = parsed
            await _prompt_winner_pick(update, context, match)
            return

        match = db.get_match(match_id)
        if not match:
            await reply_to_user(
                update,
                context,
                msg.MATCH_NOT_FOUND.format(id=match_id),
                bot_username=BOT_USERNAME,
            )
            return
        if not match or not db.match_accepts_predictions(match):
            await reply_to_user(
                update,
                context,
                msg.MATCH_CLOSED.format(id=match_id),
                bot_username=BOT_USERNAME,
            )
            return

        await _prompt_winner_pick(update, context, match)
        return

    await _show_match_picker(update, context)


async def predict_cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    participant = _ensure_participant(update)
    user_id = participant.id if participant else None
    if context.user_data.get("prediction_step") != "entering_score" and participant:
        if not _load_prediction_draft(context, participant.id):
            _clear_prediction_state(context, user_id)
            await _show_main_menu(update, context)
            return
    _clear_prediction_state(context, user_id)
    await menu_screen_response(update, context, msg.PREDICTION_CANCELLED)


async def predict_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return

    await query.answer()
    user = update.effective_user
    if not user:
        return

    participant = _ensure_participant(update)
    user_db_id = participant.id if participant else None
    if participant:
        _ensure_prediction_group_context(update, context, participant)
    parts = query.data.split(":")
    if not parts or parts[0] != "pred":
        return

    if parts[1] == "back":
        if len(parts) == 3 and parts[2] == "matches":
            _clear_prediction_state(context, user_db_id)
            await _show_match_picker(update, context)
            return
        if len(parts) == 4 and parts[2] == "winner":
            try:
                match_id = int(parts[3])
            except ValueError:
                return
            for key in ("prediction_step", "prediction_pick", "pending_score_pair"):
                context.user_data.pop(key, None)
            if user_db_id:
                db.clear_prediction_draft(user_db_id)
            match = db.get_match(match_id)
            if not match or not db.match_accepts_predictions(match):
                await _show_match_picker(update, context)
                return
            await _prompt_winner_pick(update, context, match)
            return

    if parts[1] == "double" and len(parts) == 4 and parts[2] == "off":
        try:
            match_id = int(parts[3])
        except ValueError:
            return
        if not user_db_id:
            return
        prediction = db.get_user_prediction(user_db_id, match_id)
        match = db.get_match(match_id)
        if not prediction or not prediction.is_doubled:
            await query.answer(msg.DOUBLE_ALREADY_OFF, show_alert=True)
            return
        if not match or not db.match_accepts_predictions(match):
            await query.answer(msg.MATCH_NO_LONGER_OPEN, show_alert=True)
            return
        try:
            db.save_prediction(
                user_db_id,
                match_id,
                prediction.home_score,
                prediction.away_score,
                is_doubled=False,
            )
        except ValueError:
            await query.answer(msg.MATCH_NO_LONGER_OPEN, show_alert=True)
            return
        await query.answer(msg.DOUBLE_DEACTIVATED)
        saved_text = msg.DOUBLE_SAVED_DEACTIVATED
        if match:
            home, away = _display_teams(match)
            saved_text += (
                f"\n\n#{match.id} {home} {msg.VS} {away}\n"
                f"{msg.YOUR_PICK}: {prediction.home_score}-{prediction.away_score}"
            )
        await edit_or_send_user(
            update,
            context,
            saved_text,
            _prediction_saved_keyboard(match_id, is_doubled=False),
            bot_username=BOT_USERNAME,
        )
        return

    if parts[1] == "double" and len(parts) == 4 and parts[2] == "toggle":
        try:
            match_id = int(parts[3])
        except ValueError:
            return
        match = db.get_match(match_id)
        if not match or not db.match_accepts_predictions(match):
            await _show_match_picker(update, context)
            return
        if context.user_data.get("prediction_match_id") != match_id:
            context.user_data["prediction_match_id"] = match_id
            if not context.user_data.get("double_session_edited"):
                _sync_double_from_db(context, user_db_id, match_id)
        current = bool(context.user_data.get("prediction_doubled", False))
        if current:
            _set_double_session(context, match_id, enabled=False)
            await query.answer(msg.DOUBLE_DEACTIVATED)
        else:
            error_key = db.validate_double_points(user_db_id, match_id, enable=True)
            if error_key:
                _, _, stage = db.double_points_remaining(user_db_id or 0, match_id)
                alert = {
                    "DOUBLE_LIMIT_REACHED": msg.DOUBLE_LIMIT_REACHED.format(
                        stage=stage or ""
                    ),
                    "DOUBLE_NOT_KNOCKOUT": msg.DOUBLE_NOT_KNOCKOUT,
                    "DOUBLE_NOT_AVAILABLE_STAGE": msg.DOUBLE_NOT_AVAILABLE_STAGE,
                }.get(error_key, msg.MATCH_NO_LONGER_OPEN)
                await query.answer(alert, show_alert=True)
                return
            _set_double_session(context, match_id, enabled=True)
            await query.answer(msg.DOUBLE_ACTIVATED)
        pick = context.user_data.get("prediction_pick")
        if pick:
            await _prompt_score_text(update, context, match, pick)
        else:
            await _prompt_winner_pick(update, context, match)
        return

    if len(parts) < 3:
        return

    if parts[1] == "cancel":
        _clear_prediction_state(context, user_db_id)
        await edit_or_send_user(
            update,
            context,
            msg.PREDICTION_CANCELLED,
            _main_menu_back_markup(),
            bot_username=BOT_USERNAME,
        )
        return

    if parts[1] == "match" and len(parts) == 3:
        try:
            match_id = int(parts[2])
        except ValueError:
            return

        match = db.get_match(match_id)
        if not match or not db.match_accepts_predictions(match):
            await _show_match_picker(update, context)
            return

        context.user_data.pop("double_session_edited", None)
        await _prompt_winner_pick(update, context, match)
        return

    if parts[1] == "pick" and len(parts) == 4:
        try:
            match_id = int(parts[2])
        except ValueError:
            return

        pick = parts[3]
        if pick not in {"home", "away", "draw"}:
            return

        match = db.get_match(match_id)
        if not match or not db.match_accepts_predictions(match):
            await edit_or_send_user(
                update,
                context,
                msg.MATCH_NO_LONGER_OPEN,
                _main_menu_back_markup(),
                bot_username=BOT_USERNAME,
            )
            _clear_prediction_state(context, user_db_id)
            return

        pending = context.user_data.pop("pending_score_pair", None)
        if pending:
            result = _scores_from_pick(pick, pending[0], pending[1])
            if isinstance(result, str):
                await edit_or_send_user(
                    update,
                    context,
                    f"{result}\n{msg.SEND_CANCEL}",
                    _main_menu_back_markup(),
                    bot_username=BOT_USERNAME,
                )
                return
            home_score, away_score = result
            participant = db.get_user_by_telegram_id(user.id)
            if not participant:
                return
            await _finalize_prediction(
                update,
                context,
                participant,
                match_id,
                home_score,
                away_score,
            )
            return

        await _prompt_score_text(update, context, match, pick)


async def predict_score_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if is_group_chat(update):
        return
    if not update.message or not update.message.text:
        return

    participant = _ensure_participant(update)
    if not participant:
        return

    if context.user_data.get("prediction_step") != "entering_score":
        if not _load_prediction_draft(context, participant.id):
            return

    parsed = _parse_score_input(update.message.text)
    if parsed is None:
        await reply_to_user(
            update, context, msg.INVALID_SCORE_FORMAT, bot_username=BOT_USERNAME
        )
        return

    pick = context.user_data["prediction_pick"]
    if pick == "draw":
        if parsed[0] != parsed[1]:
            await reply_to_user(
                update, context, f"{msg.DRAW_SCORES_MUST_EQUAL}\n{msg.SEND_CANCEL}",
                bot_username=BOT_USERNAME,
            )
            return
        home_score, away_score = parsed[0], parsed[1]
    else:
        result = _scores_from_pick(pick, parsed[0], parsed[1])
        if isinstance(result, str):
            await reply_to_user(
                update, context, f"{result}\n{msg.SEND_CANCEL}", bot_username=BOT_USERNAME
            )
            return
        home_score, away_score = result

    match_id = context.user_data["prediction_match_id"]
    await _finalize_prediction(
        update,
        context,
        participant,
        match_id,
        home_score,
        away_score,
    )


# Latest predicted match(es) per league team on the main "my predictions" screen.
RECENT_PREDICTIONS_PER_TEAM = 1


_ARABIC_MONTHS = (
    "",
    "يناير",
    "فبراير",
    "مارس",
    "أبريل",
    "مايو",
    "يونيو",
    "يوليو",
    "أغسطس",
    "سبتمبر",
    "أكتوبر",
    "نوفمبر",
    "ديسمبر",
)


def _match_year_month(kickoff_at: str | None) -> str | None:
    if not kickoff_at:
        return None
    text = kickoff_at.strip()
    if len(text) >= 7 and text[4] == "-" and text[:4].isdigit() and text[5:7].isdigit():
        return text[:7]
    return None


def _format_year_month_label(year_month: str) -> str:
    try:
        year_s, month_s = year_month.split("-", 1)
        month = int(month_s)
    except ValueError:
        return year_month
    if not (1 <= month <= 12):
        return year_month
    return f"{_ARABIC_MONTHS[month]} {year_s}"


def _predictions_for_team(
    predictions: list[tuple[db.Prediction, db.Match]],
    team: str,
) -> list[tuple[db.Prediction, db.Match]]:
    return [
        (prediction, match)
        for prediction, match in predictions
        if team in (match.home_team, match.away_team)
    ]


def _prediction_kickoff_key(item: tuple[db.Prediction, db.Match]) -> str:
    return item[1].kickoff_at or ""


def _recent_predictions_for_team(
    predictions: list[tuple[db.Prediction, db.Match]],
    team: str,
    *,
    limit: int = RECENT_PREDICTIONS_PER_TEAM,
) -> list[tuple[db.Prediction, db.Match]]:
    team_predictions = sorted(
        _predictions_for_team(predictions, team),
        key=_prediction_kickoff_key,
        reverse=True,
    )
    return team_predictions[: max(0, limit)]


def _archive_predictions_for_team(
    predictions: list[tuple[db.Prediction, db.Match]],
    team: str,
    *,
    recent_limit: int = RECENT_PREDICTIONS_PER_TEAM,
) -> list[tuple[db.Prediction, db.Match]]:
    recent_ids = {
        prediction.id
        for prediction, _ in _recent_predictions_for_team(
            predictions, team, limit=recent_limit
        )
    }
    return [
        (prediction, match)
        for prediction, match in _predictions_for_team(predictions, team)
        if prediction.id not in recent_ids
    ]


def _recent_predictions_by_team(
    predictions: list[tuple[db.Prediction, db.Match]],
    *,
    limit: int = RECENT_PREDICTIONS_PER_TEAM,
) -> list[tuple[str, list[tuple[db.Prediction, db.Match]]]]:
    grouped: list[tuple[str, list[tuple[db.Prediction, db.Match]]]] = []
    for team in reports.list_league_teams():
        recent = _recent_predictions_for_team(predictions, team, limit=limit)
        if recent:
            grouped.append((team, recent))
    return grouped


def _archive_teams_with_predictions(
    predictions: list[tuple[db.Prediction, db.Match]],
) -> list[tuple[int, str]]:
    teams: list[tuple[int, str]] = []
    for index, team in enumerate(reports.list_league_teams()):
        if _archive_predictions_for_team(predictions, team):
            teams.append((index, team))
    return teams


def _months_for_team_predictions(
    predictions: list[tuple[db.Prediction, db.Match]],
    team: str,
) -> list[str]:
    months: set[str] = set()
    for _, match in _predictions_for_team(predictions, team):
        year_month = _match_year_month(match.kickoff_at)
        if year_month:
            months.add(year_month)
    return sorted(months)


def _months_for_archive_team(
    predictions: list[tuple[db.Prediction, db.Match]],
    team: str,
) -> list[str]:
    months: set[str] = set()
    for _, match in _archive_predictions_for_team(predictions, team):
        year_month = _match_year_month(match.kickoff_at)
        if year_month:
            months.add(year_month)
    return sorted(months)


def _predictions_for_team_month(
    predictions: list[tuple[db.Prediction, db.Match]],
    team: str,
    year_month: str,
) -> list[tuple[db.Prediction, db.Match]]:
    return [
        (prediction, match)
        for prediction, match in _predictions_for_team(predictions, team)
        if _match_year_month(match.kickoff_at) == year_month
    ]


def _archive_predictions_for_team_month(
    predictions: list[tuple[db.Prediction, db.Match]],
    team: str,
    year_month: str,
) -> list[tuple[db.Prediction, db.Match]]:
    return [
        (prediction, match)
        for prediction, match in _archive_predictions_for_team(predictions, team)
        if _match_year_month(match.kickoff_at) == year_month
    ]


def _my_predictions_archive_team_keyboard(
    predictions: list[tuple[db.Prediction, db.Match]],
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for index, team in _archive_teams_with_predictions(predictions):
        rows.append(
            [
                InlineKeyboardButton(
                    team,
                    callback_data=f"mypred:team:{index}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                msg.MY_PREDICTIONS_BTN_RECENT,
                callback_data="mypred:menu",
            )
        ]
    )
    rows.append(_main_menu_back_row())
    return InlineKeyboardMarkup(rows)


def _my_predictions_month_keyboard(
    team_index: int,
    months: list[str],
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for year_month in months:
        rows.append(
            [
                InlineKeyboardButton(
                    _format_year_month_label(year_month),
                    callback_data=f"mypred:month:{team_index}:{year_month}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                msg.MY_PREDICTIONS_BTN_TEAMS,
                callback_data="mypred:archive",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                msg.MY_PREDICTIONS_BTN_RECENT,
                callback_data="mypred:menu",
            )
        ]
    )
    rows.append(_main_menu_back_row())
    return InlineKeyboardMarkup(rows)


def _my_predictions_month_nav_keyboard(team_index: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    msg.MY_PREDICTIONS_BTN_MONTHS,
                    callback_data=f"mypred:team:{team_index}",
                )
            ],
            [
                InlineKeyboardButton(
                    msg.MY_PREDICTIONS_BTN_TEAMS,
                    callback_data="mypred:archive",
                )
            ],
            [
                InlineKeyboardButton(
                    msg.MY_PREDICTIONS_BTN_RECENT,
                    callback_data="mypred:menu",
                )
            ],
            _main_menu_back_row(),
        ]
    )


def _my_predictions_recent_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    msg.MY_PREDICTIONS_BTN_ARCHIVE,
                    callback_data="mypred:archive",
                )
            ],
            _main_menu_back_row(),
        ]
    )


def _format_user_prediction_block(
    prediction: db.Prediction,
    match: db.Match,
    *,
    display_map: dict | None = None,
) -> str:
    from knockout_teams import resolve_match_display_teams

    home, away = resolve_match_display_teams(match, display_map=display_map)
    doubled = " ⭐" if prediction.is_doubled else ""
    line = (
        f"#{match.id} {home} {msg.VS} {away}{doubled}\n"
        f"   {msg.YOUR_PICK}: {prediction.home_score}-{prediction.away_score}"
    )
    if prediction.is_doubled:
        line += f"\n   {msg.DOUBLE_STATUS_ACTIVE}"
    if match.home_score is not None and match.away_score is not None:
        line += f"\n   {msg.ACTUAL}: {match.home_score}-{match.away_score}"
        line += (
            f"\n   {msg.POINTS_LABEL}: "
            f"{prediction.points if prediction.points is not None else 0}"
        )
    else:
        line += f"\n   {msg.POINTS_PENDING}"
    return line


def _render_recent_predictions_text(
    predictions: list[tuple[db.Prediction, db.Match]],
) -> str:
    from knockout_teams import resolved_knockout_display_map

    grouped = _recent_predictions_by_team(predictions)
    if not grouped:
        return msg.NO_PREDICTIONS

    all_matches = [match for _, items in grouped for _, match in items]
    display_map = resolved_knockout_display_map(all_matches)
    lines = [msg.MY_PREDICTIONS_RECENT_HEADER, msg.SCORING_RULES]
    for team, items in grouped:
        lines.append(msg.MY_PREDICTIONS_RECENT_TEAM.format(team=team))
        for prediction, match in items:
            lines.append(
                _format_user_prediction_block(
                    prediction, match, display_map=display_map
                )
            )
    return "\n\n".join(lines)


def _render_archive_month_predictions_text(
    team: str,
    year_month: str,
    predictions: list[tuple[db.Prediction, db.Match]],
) -> str:
    from knockout_teams import resolved_knockout_display_map

    month_label = _format_year_month_label(year_month)
    header = msg.MY_PREDICTIONS_MONTH_HEADER.format(team=team, month=month_label)
    month_predictions = _archive_predictions_for_team_month(
        predictions, team, year_month
    )
    if not month_predictions:
        return (
            f"{header}\n\n"
            f"{msg.MY_PREDICTIONS_MONTH_EMPTY.format(team=team, month=month_label)}"
        )

    matches = [match for _, match in month_predictions]
    display_map = resolved_knockout_display_map(matches)
    lines = [header, msg.SCORING_RULES]
    for prediction, match in month_predictions:
        lines.append(
            _format_user_prediction_block(
                prediction, match, display_map=display_map
            )
        )
    return "\n\n".join(lines)


# Backward-compatible alias used by older tests.
def _render_team_month_predictions_text(
    team: str,
    year_month: str,
    predictions: list[tuple[db.Prediction, db.Match]],
) -> str:
    return _render_archive_month_predictions_text(team, year_month, predictions)


async def _show_my_predictions_recent(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    *,
    predictions: list[tuple[db.Prediction, db.Match]],
    edit: bool,
) -> None:
    text = _render_recent_predictions_text(predictions)
    markup = _my_predictions_recent_keyboard()
    if edit:
        await edit_or_send_user(
            update,
            context,
            text,
            markup,
            bot_username=BOT_USERNAME,
        )
    else:
        await menu_screen_response(
            update,
            context,
            text,
            reply_markup=markup,
        )


async def _show_my_predictions_archive_teams(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    *,
    predictions: list[tuple[db.Prediction, db.Match]],
    edit: bool,
) -> None:
    archive_teams = _archive_teams_with_predictions(predictions)
    if not archive_teams:
        text = msg.MY_PREDICTIONS_ARCHIVE_EMPTY
        markup = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        msg.MY_PREDICTIONS_BTN_RECENT,
                        callback_data="mypred:menu",
                    )
                ],
                _main_menu_back_row(),
            ]
        )
    else:
        text = msg.MY_PREDICTIONS_ARCHIVE_PICK_TEAM
        markup = _my_predictions_archive_team_keyboard(predictions)

    if edit:
        await edit_or_send_user(
            update,
            context,
            text,
            markup,
            bot_username=BOT_USERNAME,
        )
    else:
        await menu_screen_response(
            update,
            context,
            text,
            reply_markup=markup,
        )


async def _show_my_predictions_months(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    *,
    team: str,
    team_index: int,
    predictions: list[tuple[db.Prediction, db.Match]],
    edit: bool,
) -> None:
    months = _months_for_archive_team(predictions, team)
    if not months:
        text = (
            f"{msg.MY_PREDICTIONS_TEAM_HEADER.format(team=team)}\n\n"
            f"{msg.MY_PREDICTIONS_ARCHIVE_TEAM_EMPTY.format(team=team)}"
        )
        markup = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        msg.MY_PREDICTIONS_BTN_TEAMS,
                        callback_data="mypred:archive",
                    )
                ],
                [
                    InlineKeyboardButton(
                        msg.MY_PREDICTIONS_BTN_RECENT,
                        callback_data="mypred:menu",
                    )
                ],
                _main_menu_back_row(),
            ]
        )
    else:
        text = msg.MY_PREDICTIONS_ARCHIVE_PICK_MONTH.format(team=team)
        markup = _my_predictions_month_keyboard(team_index, months)

    if edit:
        await edit_or_send_user(
            update,
            context,
            text,
            markup,
            bot_username=BOT_USERNAME,
        )
    else:
        await menu_screen_response(
            update,
            context,
            text,
            reply_markup=markup,
        )


async def my_predictions_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    if not user:
        return

    participant = _ensure_participant(update)
    if not participant:
        await reply_to_user(
            update, context, msg.NOT_JOINED, bot_username=BOT_USERNAME
        )
        return

    _track_group_member(update, participant)
    try:
        db.sync_live_match_scores(full_scan=False)
    except Exception:
        logger.exception("sync_live_match_scores failed in my_predictions_command")
    predictions = db.get_user_predictions(participant.id)
    if not predictions:
        await menu_screen_response(update, context, msg.NO_PREDICTIONS)
        return

    await _show_my_predictions_recent(
        update,
        context,
        predictions=predictions,
        edit=False,
    )


async def my_predictions_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    query = update.callback_query
    if not query or not query.data:
        return

    user = update.effective_user
    if not user:
        return

    participant = _ensure_participant(update)
    if not participant:
        await query.answer(msg.NOT_JOINED, show_alert=True)
        return

    await query.answer()
    parts = query.data.split(":")
    if len(parts) < 2 or parts[0] != "mypred":
        return

    action = parts[1]
    try:
        db.sync_live_match_scores(full_scan=False)
    except Exception:
        logger.exception("sync_live_match_scores failed in my_predictions_callback")
    predictions = db.get_user_predictions(participant.id)

    if action == "menu":
        if not predictions:
            await edit_or_send_user(
                update,
                context,
                msg.NO_PREDICTIONS,
                bot_username=BOT_USERNAME,
            )
            return
        await _show_my_predictions_recent(
            update,
            context,
            predictions=predictions,
            edit=True,
        )
        return

    if action == "archive":
        await _show_my_predictions_archive_teams(
            update,
            context,
            predictions=predictions,
            edit=True,
        )
        return

    if action == "team" and len(parts) >= 3:
        try:
            team_index = int(parts[2])
        except ValueError:
            return
        team = _resolve_league_team(parts[2])
        if not team:
            return
        await _show_my_predictions_months(
            update,
            context,
            team=team,
            team_index=team_index,
            predictions=predictions,
            edit=True,
        )
        return

    if action == "month" and len(parts) >= 4:
        try:
            team_index = int(parts[2])
        except ValueError:
            return
        team = _resolve_league_team(parts[2])
        year_month = parts[3]
        if not team or _match_year_month(f"{year_month}-01") != year_month:
            return
        text = _render_archive_month_predictions_text(team, year_month, predictions)
        await edit_or_send_user(
            update,
            context,
            text,
            _my_predictions_month_nav_keyboard(team_index),
            bot_username=BOT_USERNAME,
        )
        return



async def leaderboard_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    participant = None
    if user:
        participant = db.get_user_by_telegram_id(user.id)
        if not participant:
            participant = db.upsert_user(
                user.id, user.username, user.full_name or user.username or str(user.id)
            )
        _track_group_member(update, participant)

    group_chat_id, need_picker = _resolve_leaderboard_group(
        update, context, participant
    )
    if need_picker and participant:
        await _show_group_leaderboard_picker(update, context, participant)
        return

    telegram_id = user.id if user else None
    await send_leaderboard(
        update,
        context,
        viewer_telegram_id=telegram_id,
        group_chat_id=group_chat_id,
    )


STALE_KEYBOARD_LABELS = {
    "⚽ توقع",
    "📅 المباريات",
    "🏆 المتصدرين",
    "📋 توقعاتي",
    "توقع",
    "المباريات",
    "المتصدرين",
    "توقعاتي",
    "📋 تقارير التوقعات",
    msg.BTN_MATCHES,
    msg.BTN_PREDICT,
    msg.BTN_MY_PREDICTIONS,
    msg.BTN_LEADERBOARD,
    msg.BTN_CANCEL,
    msg.BTN_HELP,
    msg.BTN_BACK_MENU,
    msg.BTN_ADMIN_PREDICTIONS,
}


async def stale_keyboard_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    if is_group_chat(update):
        return
    if not update.message or not update.message.text:
        return
    label = update.message.text.strip()
    if label not in STALE_KEYBOARD_LABELS:
        return
    if context.user_data.get("prediction_step") == "entering_score":
        return

    context.args = None
    routes = {
        "⚽ توقع": predict_command,
        "توقع": predict_command,
        msg.BTN_PREDICT: predict_command,
        "📅 المباريات": matches_command,
        "المباريات": matches_command,
        msg.BTN_MATCHES: matches_command,
        "🏆 المتصدرين": leaderboard_command,
        "المتصدرين": leaderboard_command,
        msg.BTN_LEADERBOARD: leaderboard_command,
        "📋 توقعاتي": my_predictions_command,
        "توقعاتي": my_predictions_command,
        msg.BTN_MY_PREDICTIONS: my_predictions_command,
        msg.BTN_CANCEL: predict_cancel_command,
        msg.BTN_HELP: help_command,
        msg.BTN_BACK_MENU: _show_main_menu,
        msg.BTN_ADMIN_PREDICTIONS: admin_predictions_command,
        "📋 تقارير التوقعات": admin_predictions_command,
    }
    handler = routes.get(label, start_command)
    await handler(update, context)


async def add_match_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    if len(context.args) < 2:
        await reply_to_user(
            update, context, msg.ADDMATCH_USAGE, bot_username=BOT_USERNAME
        )
        return

    if len(context.args) == 2:
        home_team, away_team = context.args
        kickoff_at = None
    else:
        home_team = context.args[0]
        away_team = context.args[1]
        kickoff_at = " ".join(context.args[2:])

    match = db.add_match(home_team, away_team, kickoff_at)
    await reply_to_user(
        update,
        context,
        msg.MATCH_CREATED.format(match=format_match(match), id=match.id),
        bot_username=BOT_USERNAME,
    )


async def set_prediction_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    if len(context.args) < 3:
        await reply_to_user(
            update, context, msg.SETPREDICTION_USAGE, bot_username=BOT_USERNAME
        )
        return

    try:
        telegram_id = int(context.args[0])
        match_id = int(context.args[1])
    except ValueError:
        await reply_to_user(
            update, context, msg.SCORES_MUST_BE_NUMBERS, bot_username=BOT_USERNAME
        )
        return

    score_text = context.args[2] if len(context.args) == 3 else "-".join(context.args[2:])
    parsed = _parse_score_input(score_text)
    if parsed is None:
        await reply_to_user(
            update, context, msg.INVALID_SCORE_FORMAT, bot_username=BOT_USERNAME
        )
        return

    participant = db.get_user_by_telegram_id(telegram_id)
    if not participant:
        await reply_to_user(
            update, context, msg.USER_NOT_FOUND, bot_username=BOT_USERNAME
        )
        return

    match = db.get_match(match_id)
    if not match:
        await reply_to_user(
            update,
            context,
            msg.MATCH_NOT_FOUND.format(id=match_id),
            bot_username=BOT_USERNAME,
        )
        return

    home_score, away_score = parsed
    try:
        prediction, _ = db.save_prediction(
            participant.id,
            match_id,
            home_score,
            away_score,
            allow_closed=True,
        )
    except ValueError as exc:
        await reply_to_user(
            update, context, str(exc), bot_username=BOT_USERNAME
        )
        return

    db.recalculate_all_prediction_points()
    points = prediction.points if prediction.points is not None else 0
    await reply_to_user(
        update,
        context,
        msg.PREDICTION_SET.format(
            home=match.home_team,
            vs=msg.VS,
            away=match.away_team,
            score=f"{home_score}-{away_score}",
            points=points,
        ),
        bot_username=BOT_USERNAME,
    )


async def set_result_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    if len(context.args) != 3:
        await reply_to_user(
            update, context, msg.SETRESULT_USAGE, bot_username=BOT_USERNAME
        )
        return

    try:
        match_id = int(context.args[0])
        home_score = int(context.args[1])
        away_score = int(context.args[2])
    except ValueError:
        await reply_to_user(
            update, context, msg.SCORES_MUST_BE_NUMBERS, bot_username=BOT_USERNAME
        )
        return

    match = db.set_match_result(match_id, home_score, away_score)
    if not match:
        await reply_to_user(
            update,
            context,
            msg.MATCH_NOT_FOUND.format(id=match_id),
            bot_username=BOT_USERNAME,
        )
        return

    # Belt-and-suspenders: rescore every finished match after admin entry.
    db.recalculate_all_prediction_points()
    scored = int(getattr(match, "_predictions_scored", 0) or 0)
    await reply_to_user(
        update,
        context,
        msg.RESULT_RECORDED.format(match=format_match(match), scored=scored),
        bot_username=BOT_USERNAME,
    )


async def list_all_matches_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    matches = db.list_matches(open_only=False)
    if not matches:
        await reply_to_user(
            update, context, msg.NO_MATCHES_YET, bot_username=BOT_USERNAME
        )
        return

    lines = [msg.ALL_MATCHES] + _format_match_lines(matches)
    await reply_to_user(
        update, context, "\n\n".join(lines), bot_username=BOT_USERNAME
    )


async def close_match_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    if len(context.args) != 1:
        await reply_to_user(
            update, context, msg.CLOSEMATCH_USAGE, bot_username=BOT_USERNAME
        )
        return

    try:
        match_id = int(context.args[0])
    except ValueError:
        await reply_to_user(
            update, context, msg.MATCH_ID_NOT_NUMBER, bot_username=BOT_USERNAME
        )
        return

    match = db.get_match(match_id)
    if not match:
        await reply_to_user(
            update,
            context,
            msg.MATCH_NOT_FOUND.format(id=match_id),
            bot_username=BOT_USERNAME,
        )
        return

    db.close_match(match_id)
    await reply_to_user(
        update,
        context,
        msg.MATCH_NOW_CLOSED.format(id=match_id),
        bot_username=BOT_USERNAME,
    )


async def open_match_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    if len(context.args) < 1:
        await reply_to_user(
            update, context, msg.OPENMATCH_USAGE, bot_username=BOT_USERNAME
        )
        return

    try:
        match_id = int(context.args[0])
    except ValueError:
        await reply_to_user(
            update, context, msg.MATCH_ID_NOT_NUMBER, bot_username=BOT_USERNAME
        )
        return

    clear_result = len(context.args) >= 2 and context.args[1].lower() == "clear"
    existing = db.get_match(match_id)
    if not existing:
        await reply_to_user(
            update,
            context,
            msg.MATCH_NOT_FOUND.format(id=match_id),
            bot_username=BOT_USERNAME,
        )
        return

    match = db.open_match(match_id, clear_result=clear_result)
    if not match:
        await reply_to_user(
            update,
            context,
            msg.MATCH_NOT_FOUND.format(id=match_id),
            bot_username=BOT_USERNAME,
        )
        return

    await reply_to_user(
        update,
        context,
        msg.MATCH_NOW_OPEN.format(id=match_id, match=format_match(match)),
        bot_username=BOT_USERNAME,
    )


def _resolve_remind_group_chat_id() -> int | None:
    """Primary alkora group chat id for reminders."""
    if ALKORAM3NA_GROUP_CHAT_ID.lstrip("-").isdigit():
        return int(ALKORAM3NA_GROUP_CHAT_ID)
    return db.primary_group_chat_id()


def _format_remind_match_line(match: db.Match) -> str:
    """Compact line: teams + kickoff only."""
    from knockout_teams import resolve_match_display_teams

    home, away = resolve_match_display_teams(match)
    kickoff = (match.kickoff_at or "").strip() or "—"
    return f"{home} {msg.VS} {away}\n{kickoff}"


def build_predict_reminder_text(extra: str = "") -> str:
    """Short group reminder: open matches and kickoff times only."""
    note = (extra or "").strip()
    matches = db.list_next_open_match_per_league_club()
    open_matches = [m for m in matches if db.match_accepts_predictions(m)]
    if not open_matches:
        text = msg.REMINDGROUP_NO_MATCHES
        if note:
            text = f"{note}\n\n{text}"
        return text

    lines = [_format_remind_match_line(m) for m in open_matches]
    body = "\n\n".join(lines)
    if note:
        return f"{note}\n\n{body}"
    return f"{msg.REMINDGROUP_HEADER}\n\n{body}"


def _remind_group_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    msg.BTN_OPEN_PREDICT,
                    url=f"https://t.me/{BOT_USERNAME}?start=predict",
                )
            ]
        ]
    )


async def remind_group_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Admin: post a predict reminder into the configured Telegram group."""
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    if context.args and context.args[0].lower() in {"help", "usage", "?"}:
        await reply_to_user(
            update, context, msg.REMINDGROUP_USAGE, bot_username=BOT_USERNAME
        )
        return

    chat_id = _resolve_remind_group_chat_id()
    if chat_id is None:
        await reply_to_user(
            update, context, msg.REMINDGROUP_NO_GROUP, bot_username=BOT_USERNAME
        )
        return

    extra = " ".join(context.args).strip() if context.args else ""
    text = build_predict_reminder_text(extra)
    try:
        await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=_remind_group_keyboard(),
            disable_web_page_preview=True,
        )
    except Exception as exc:
        logger.exception("remindgroup failed for chat %s", chat_id)
        await reply_to_user(
            update,
            context,
            msg.REMINDGROUP_FAILED.format(error=str(exc)),
            bot_username=BOT_USERNAME,
        )
        return

    await reply_to_user(
        update, context, msg.REMINDGROUP_SENT, bot_username=BOT_USERNAME
    )


def build_kickoff_predictions_text(match: db.Match) -> str:
    text = reports.format_kickoff_predictions_message(match)
    if len(text) > 3900:
        return text[:3900] + "\n…"
    return text


async def send_kickoff_predictions_to_group(
    bot,
    match: db.Match,
    *,
    chat_id: int | None = None,
    force: bool = False,
) -> str:
    """Post locked-in predictions for a kicked-off match to the alkora group.

    Announcement only — does not change match results, prediction points,
    or the leaderboard.

    Returns one of: "sent", "already", "no_predictions", "no_group".
    Raises on Telegram send failures.
    """
    target = chat_id if chat_id is not None else _resolve_remind_group_chat_id()
    if target is None:
        return "no_group"
    if not force and db.kickoff_predictions_posted(match.id):
        return "already"
    if not db.list_predictions_for_match(match.id):
        return "no_predictions"

    text = build_kickoff_predictions_text(match)
    await bot.send_message(
        chat_id=target,
        text=text,
        disable_web_page_preview=True,
    )
    db.mark_kickoff_predictions_posted(match.id)
    return "sent"


async def post_due_kickoff_predictions(bot) -> int:
    """Auto-post predictions for matches that just kicked off. Returns sent count."""
    chat_id = _resolve_remind_group_chat_id()
    if chat_id is None:
        return 0

    sent = 0
    for match in db.list_matches_ready_for_kickoff_prediction_post():
        try:
            result = await send_kickoff_predictions_to_group(
                bot, match, chat_id=chat_id
            )
        except Exception:
            logger.exception(
                "Kickoff predictions post failed for match #%s", match.id
            )
            continue
        if result == "sent":
            sent += 1
            logger.info(
                "Posted kickoff predictions for match #%s to group %s",
                match.id,
                chat_id,
            )
    return sent


async def postkickoff_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Admin: manually post one match's predictions to the group."""
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    if not context.args or context.args[0].lower() in {"help", "usage", "?"}:
        await reply_to_user(
            update, context, msg.POSTKICKOFF_USAGE, bot_username=BOT_USERNAME
        )
        return

    try:
        match_id = int(context.args[0])
    except ValueError:
        await reply_to_user(
            update, context, msg.MATCH_ID_NOT_NUMBER, bot_username=BOT_USERNAME
        )
        return

    match = db.get_match(match_id)
    if not match:
        await reply_to_user(
            update,
            context,
            msg.MATCH_NOT_FOUND.format(id=match_id),
            bot_username=BOT_USERNAME,
        )
        return

    try:
        result = await send_kickoff_predictions_to_group(bot=context.bot, match=match, force=True)
    except Exception as exc:
        logger.exception("postkickoff failed for match #%s", match_id)
        await reply_to_user(
            update,
            context,
            msg.POSTKICKOFF_FAILED.format(error=str(exc)),
            bot_username=BOT_USERNAME,
        )
        return

    if result == "no_group":
        text = msg.REMINDGROUP_NO_GROUP
    elif result == "no_predictions":
        text = msg.POSTKICKOFF_NO_PREDICTIONS
    elif result == "already":
        text = msg.POSTKICKOFF_ALREADY
    else:
        text = msg.POSTKICKOFF_SENT.format(id=match_id)
    await reply_to_user(update, context, text, bot_username=BOT_USERNAME)


async def broadcast_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    if not context.args or context.args[0].lower() != "confirm":
        await reply_to_user(
            update,
            context,
            msg.BROADCAST_USAGE.format(count=db.count_bot_users()),
            bot_username=BOT_USERNAME,
        )
        return

    text = " ".join(context.args[1:]).strip()
    image = image_source_message(update.message)
    if not text and update.message and update.message.reply_to_message and not image:
        replied = update.message.reply_to_message
        text = (replied.text or replied.caption or "").strip()
    if not text and not image:
        await reply_to_user(
            update, context, msg.BROADCAST_EMPTY, bot_username=BOT_USERNAME
        )
        return

    recipients = db.list_user_telegram_ids()
    await reply_to_user(
        update,
        context,
        msg.BROADCAST_STARTED.format(total=len(recipients)),
        bot_username=BOT_USERNAME,
    )
    if image and image.chat:
        caption = copy_caption_for_command(
            text,
            image_is_command_message=image is update.message,
        )
        stats = await broadcast_image(
            context.bot,
            recipients,
            from_chat_id=image.chat.id,
            message_id=image.message_id,
            caption=caption,
        )
    else:
        stats = await broadcast_message(context.bot, text, recipients)
    await reply_to_user(
        update,
        context,
        msg.BROADCAST_DONE.format(**stats),
        bot_username=BOT_USERNAME,
    )


async def senduser_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    image = image_source_message(update.message)
    if not context.args:
        await reply_to_user(
            update, context, msg.SENDUSER_USAGE, bot_username=BOT_USERNAME
        )
        return
    if len(context.args) < 2 and not image:
        await reply_to_user(
            update, context, msg.SENDUSER_USAGE, bot_username=BOT_USERNAME
        )
        return

    participant = db.resolve_user_ref(context.args[0])
    if not participant:
        await reply_to_user(
            update, context, msg.SENDUSER_NOT_FOUND, bot_username=BOT_USERNAME
        )
        return

    text = " ".join(context.args[1:]).strip()
    if not text and not image:
        await reply_to_user(
            update, context, msg.SENDUSER_USAGE, bot_username=BOT_USERNAME
        )
        return

    if image and image.chat:
        caption = copy_caption_for_command(
            text,
            image_is_command_message=image is update.message,
        )
        result = await send_user_image(
            context.bot,
            participant.telegram_id,
            from_chat_id=image.chat.id,
            message_id=image.message_id,
            caption=caption,
        )
    else:
        result = await send_user_message(context.bot, participant.telegram_id, text)
    if result == "sent":
        await reply_to_user(
            update,
            context,
            msg.SENDUSER_SENT.format(name=participant.display_name),
            bot_username=BOT_USERNAME,
        )
    elif result == "blocked":
        await reply_to_user(
            update, context, msg.SENDUSER_BLOCKED, bot_username=BOT_USERNAME
        )
    else:
        await reply_to_user(
            update, context, msg.SENDUSER_FAILED, bot_username=BOT_USERNAME
        )


async def admin_image_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Handle /broadcast and /senduser when they are photo captions."""
    user = update.effective_user
    if not user or not is_admin(user.id) or not update.message:
        return
    parsed = split_bot_command(update.message.caption)
    if not parsed:
        return
    command, args = parsed
    context.args = args
    if command == "broadcast":
        await broadcast_command(update, context)
    elif command == "senduser":
        await senduser_command(update, context)


async def sync_scores_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    stats = db.score_all_finished_matches()
    await reply_to_user(
        update,
        context,
        msg.SYNCSCORES_DONE.format(
            results_updated=stats["results_updated"],
            predictions_scored=stats["predictions_scored"],
            predictions_unscored=stats.get("predictions_unscored", 0),
            matches_missing_results=stats.get("matches_missing_results", 0),
            espn_skipped=stats["espn_skipped"],
        ),
        bot_username=BOT_USERNAME,
    )


def _admin_predictions_menu_keyboard() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for index, team in enumerate(reports.list_league_teams()):
        rows.append(
            [
                InlineKeyboardButton(
                    f"💾 Excel · {team}",
                    callback_data=f"adminpred:scope:team:{index}",
                )
            ]
        )
    rows.extend(
        [
            [InlineKeyboardButton(msg.BTN_ADMIN_MATCH_TABLE, callback_data="adminpred:photopick")],
            [InlineKeyboardButton(msg.BTN_REMIND_GROUP, callback_data="adminpred:remindgroup")],
            [InlineKeyboardButton(msg.ADMIN_PREDICTIONS_SAVED, callback_data="adminpred:saved")],
            [InlineKeyboardButton(msg.BTN_ADMIN_COMMANDS, callback_data="adminpred:commands")],
            [InlineKeyboardButton(msg.BTN_BACK_MENU, callback_data="menu:main")],
        ]
    )
    return InlineKeyboardMarkup(rows)


def _admin_commands_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(msg.ADMIN_PREDICTIONS_BTN_BACK, callback_data="adminpred:menu")],
        ]
    )


def _admin_scope_action_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    msg.ADMIN_PREDICTIONS_BTN_VIEW,
                    callback_data="adminpred:view",
                ),
                InlineKeyboardButton(
                    msg.ADMIN_PREDICTIONS_BTN_SAVE,
                    callback_data="adminpred:save",
                ),
            ],
            [InlineKeyboardButton(msg.ADMIN_PREDICTIONS_BTN_BACK, callback_data="adminpred:menu")],
        ]
    )


def _admin_team_picker_keyboard(*, callback_prefix: str) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for index, team in enumerate(reports.list_league_teams()):
        rows.append(
            [
                InlineKeyboardButton(
                    team,
                    callback_data=f"{callback_prefix}:{index}",
                )
            ]
        )
    rows.append(
        [InlineKeyboardButton(msg.ADMIN_PREDICTIONS_BTN_BACK, callback_data="adminpred:menu")]
    )
    return InlineKeyboardMarkup(rows)


def _resolve_league_team(index_text: str) -> str | None:
    teams = reports.list_league_teams()
    try:
        index = int(index_text)
    except ValueError:
        return None
    if 0 <= index < len(teams):
        return teams[index]
    return None


def _store_admin_scope(
    context: ContextTypes.DEFAULT_TYPE,
    scope_type: str,
    scope_key: str,
) -> None:
    context.user_data["adminpred_scope"] = {
        "type": scope_type,
        "key": scope_key,
    }


def _current_admin_scope(
    context: ContextTypes.DEFAULT_TYPE,
) -> tuple[str, str] | None:
    scope = context.user_data.get("adminpred_scope")
    if not scope:
        return None
    return scope["type"], scope["key"]


async def _send_admin_report_document(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    path,
    caption: str,
) -> bool:
    user = update.effective_user
    if not user:
        return False

    chat_id = user.id if is_group_chat(update) else update.effective_chat.id
    with open(path, "rb") as handle:
        await context.bot.send_document(
            chat_id=chat_id,
            document=handle,
            filename=path.name,
            caption=caption,
        )
    return True


def _admin_available_matches(
    *,
    now: datetime | None = None,
) -> list[db.Match]:
    """Matches currently inside the 72h prediction window (same as user picker)."""
    return db.list_next_open_match_per_league_club(now=now)


def _admin_archive_matches_for_team(
    team: str,
    *,
    now: datetime | None = None,
) -> list[db.Match]:
    available_ids = {match.id for match in _admin_available_matches(now=now)}
    return [
        match
        for match in reports.matches_for_scope("team", team)
        if match.id not in available_ids
    ]


def _admin_archive_teams(
    *,
    now: datetime | None = None,
) -> list[tuple[int, str]]:
    teams: list[tuple[int, str]] = []
    for index, team in enumerate(reports.list_league_teams()):
        if _admin_archive_matches_for_team(team, now=now):
            teams.append((index, team))
    return teams


def _admin_match_photo_team_keyboard() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for index, team in _admin_archive_teams():
        rows.append(
            [
                InlineKeyboardButton(
                    team,
                    callback_data=f"adminpred:phototeam:{index}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                msg.ADMIN_MATCH_TABLE_BTN_AVAILABLE,
                callback_data="adminpred:photopick",
            )
        ]
    )
    rows.append(
        [InlineKeyboardButton(msg.ADMIN_PREDICTIONS_BTN_BACK, callback_data="adminpred:menu")]
    )
    return InlineKeyboardMarkup(rows)


def _months_for_matches(matches: list[db.Match]) -> list[str]:
    months: set[str] = set()
    for match in matches:
        year_month = _match_year_month(match.kickoff_at)
        if year_month:
            months.add(year_month)
    return sorted(months)


def _matches_for_month(matches: list[db.Match], year_month: str) -> list[db.Match]:
    return [
        match
        for match in matches
        if _match_year_month(match.kickoff_at) == year_month
    ]


def _admin_match_table_month_keyboard(
    team_index: int,
    months: list[str],
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for year_month in months:
        rows.append(
            [
                InlineKeyboardButton(
                    _format_year_month_label(year_month),
                    callback_data=f"adminpred:photomonth:{team_index}:{year_month}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                msg.ADMIN_MATCH_TABLE_BTN_TEAMS,
                callback_data="adminpred:photoarchive",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                msg.ADMIN_MATCH_TABLE_BTN_AVAILABLE,
                callback_data="adminpred:photopick",
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def _admin_match_photo_picker_keyboard(
    matches: list[db.Match],
    *,
    team_index: int | None = None,
    available: bool = False,
) -> InlineKeyboardMarkup:
    from knockout_teams import resolved_knockout_display_map

    display_map = resolved_knockout_display_map(matches) if matches else {}
    rows: list[list[InlineKeyboardButton]] = []
    for match in matches[:30]:
        home, away = display_map.get(match.id, (match.home_team, match.away_team))
        label = f"#{match.id} {home} {msg.VS} {away}"
        if len(label) > 60:
            label = label[:57] + "…"
        rows.append(
            [
                InlineKeyboardButton(
                    label,
                    callback_data=f"adminpred:photo:{match.id}",
                )
            ]
        )
    if available:
        rows.append(
            [
                InlineKeyboardButton(
                    msg.ADMIN_MATCH_TABLE_BTN_ARCHIVE,
                    callback_data="adminpred:photoarchive",
                )
            ]
        )
        rows.append(
            [
                InlineKeyboardButton(
                    msg.ADMIN_PREDICTIONS_BTN_BACK,
                    callback_data="adminpred:menu",
                )
            ]
        )
    elif team_index is None:
        rows.append(
            [
                InlineKeyboardButton(
                    msg.ADMIN_MATCH_TABLE_BTN_AVAILABLE,
                    callback_data="adminpred:photopick",
                )
            ]
        )
    else:
        rows.append(
            [
                InlineKeyboardButton(
                    msg.ADMIN_MATCH_TABLE_BTN_MONTHS,
                    callback_data=f"adminpred:phototeam:{team_index}",
                )
            ]
        )
        rows.append(
            [
                InlineKeyboardButton(
                    msg.ADMIN_MATCH_TABLE_BTN_TEAMS,
                    callback_data="adminpred:photoarchive",
                )
            ]
        )
    return InlineKeyboardMarkup(rows)


async def _show_match_table_available(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    *,
    edit: bool = False,
) -> None:
    matches = _admin_available_matches()
    if not matches:
        text = msg.ADMIN_MATCH_TABLE_AVAILABLE_EMPTY
        markup = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        msg.ADMIN_MATCH_TABLE_BTN_ARCHIVE,
                        callback_data="adminpred:photoarchive",
                    )
                ],
                [
                    InlineKeyboardButton(
                        msg.ADMIN_PREDICTIONS_BTN_BACK,
                        callback_data="adminpred:menu",
                    )
                ],
            ]
        )
    else:
        text = msg.ADMIN_MATCH_TABLE_PICK_AVAILABLE
        markup = _admin_match_photo_picker_keyboard(matches, available=True)

    if edit:
        await edit_or_send_user(
            update,
            context,
            text,
            reply_markup=markup,
            bot_username=BOT_USERNAME,
        )
    else:
        await reply_to_user(
            update,
            context,
            text,
            reply_markup=markup,
            bot_username=BOT_USERNAME,
        )


async def _show_match_table_team_picker(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    *,
    edit: bool = False,
) -> None:
    """Archive entry: teams that still have previous (non-available) matches."""
    archive_teams = _admin_archive_teams()
    if not archive_teams:
        text = msg.ADMIN_MATCH_TABLE_ARCHIVE_EMPTY
        markup = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        msg.ADMIN_MATCH_TABLE_BTN_AVAILABLE,
                        callback_data="adminpred:photopick",
                    )
                ],
                [
                    InlineKeyboardButton(
                        msg.ADMIN_PREDICTIONS_BTN_BACK,
                        callback_data="adminpred:menu",
                    )
                ],
            ]
        )
    else:
        text = msg.ADMIN_MATCH_TABLE_ARCHIVE_PICK_TEAM
        markup = _admin_match_photo_team_keyboard()

    if edit:
        await edit_or_send_user(
            update,
            context,
            text,
            reply_markup=markup,
            bot_username=BOT_USERNAME,
        )
    else:
        await reply_to_user(
            update,
            context,
            text,
            reply_markup=markup,
            bot_username=BOT_USERNAME,
        )


async def _show_match_table_month_picker(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    team_key: str,
    team_index: int,
) -> None:
    matches = _admin_archive_matches_for_team(team_key)
    if not matches:
        await edit_or_send_user(
            update,
            context,
            msg.ADMIN_MATCH_TABLE_EMPTY_STAGE.format(stage=team_key),
            reply_markup=_admin_match_photo_team_keyboard(),
            bot_username=BOT_USERNAME,
        )
        return

    months = _months_for_matches(matches)
    context.user_data["adminphoto_team"] = team_key
    context.user_data["adminphoto_team_index"] = team_index
    if not months:
        await edit_or_send_user(
            update,
            context,
            msg.ADMIN_MATCH_TABLE_EMPTY_STAGE.format(stage=team_key),
            reply_markup=_admin_match_photo_team_keyboard(),
            bot_username=BOT_USERNAME,
        )
        return

    await edit_or_send_user(
        update,
        context,
        msg.ADMIN_MATCH_TABLE_PICK_MONTH.format(team=team_key),
        reply_markup=_admin_match_table_month_keyboard(team_index, months),
        bot_username=BOT_USERNAME,
    )


async def _show_match_table_match_picker(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    team_key: str,
    *,
    team_index: int,
    year_month: str,
) -> None:
    matches = _admin_archive_matches_for_team(team_key)
    month_matches = _matches_for_month(matches, year_month)
    month_label = _format_year_month_label(year_month)
    if not month_matches:
        await edit_or_send_user(
            update,
            context,
            msg.ADMIN_MATCH_TABLE_EMPTY_MONTH.format(
                team=team_key, month=month_label
            ),
            reply_markup=_admin_match_table_month_keyboard(
                team_index, _months_for_matches(matches)
            ),
            bot_username=BOT_USERNAME,
        )
        return

    context.user_data["adminphoto_team"] = team_key
    context.user_data["adminphoto_team_index"] = team_index
    context.user_data["adminphoto_month"] = year_month
    await edit_or_send_user(
        update,
        context,
        msg.ADMIN_MATCH_TABLE_PICK_MATCH_MONTH.format(
            team=team_key, month=month_label
        ),
        reply_markup=_admin_match_photo_picker_keyboard(
            month_matches, team_index=team_index
        ),
        bot_username=BOT_USERNAME,
    )


async def _send_match_prediction_table(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    match: db.Match,
) -> None:
    user = update.effective_user
    if not user:
        return

    text = reports.format_match_prediction_table(match)
    if len(text) > 3900:
        text = text[:3900] + "\n…"
    chat_id = user.id if is_group_chat(update) else update.effective_chat.id
    await context.bot.send_message(chat_id=chat_id, text=text)

    # Also save + send Excel (one sheet for this match).
    path, saved = reports.save_match_prediction_export(
        match,
        saved_by_telegram_id=user.id,
    )
    await _send_admin_report_document(
        update,
        context,
        path,
        msg.ADMIN_PREDICTIONS_FILE_CAPTION.format(label=saved.scope_label),
    )


async def match_table_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    if not context.args:
        await _show_match_table_available(update, context)
        return

    try:
        match_id = int(context.args[0])
    except ValueError:
        await reply_to_user(
            update,
            context,
            msg.MATCH_ID_NOT_NUMBER,
            bot_username=BOT_USERNAME,
        )
        return

    match = db.get_match(match_id)
    if not match:
        await reply_to_user(
            update,
            context,
            msg.MATCH_NOT_FOUND.format(id=match_id),
            bot_username=BOT_USERNAME,
        )
        return

    await _send_match_prediction_table(update, context, match)


async def match_photo_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Backward-compatible alias for /matchtable."""
    await match_table_command(update, context)


async def admin_predictions_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    await reply_to_user(
        update,
        context,
        msg.ADMIN_PREDICTIONS_MENU,
        reply_markup=_admin_predictions_menu_keyboard(),
        bot_username=BOT_USERNAME,
    )


async def admin_help_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    await reply_to_user(
        update,
        context,
        msg.ADMIN_COMMANDS_TEXT,
        reply_markup=_admin_commands_keyboard(),
        bot_username=BOT_USERNAME,
    )


async def admin_predictions_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    query = update.callback_query
    if not query or not query.data:
        return

    user = update.effective_user
    if not user or not is_admin(user.id):
        await query.answer(msg.ADMIN_ONLY, show_alert=True)
        return

    await query.answer()
    parts = query.data.split(":")
    if len(parts) < 2 or parts[0] != "adminpred":
        return

    action = parts[1]

    if action == "menu":
        await edit_or_send_user(
            update,
            context,
            msg.ADMIN_PREDICTIONS_MENU,
            reply_markup=_admin_predictions_menu_keyboard(),
            bot_username=BOT_USERNAME,
        )
        return

    if action == "commands":
        await edit_or_send_user(
            update,
            context,
            msg.ADMIN_COMMANDS_TEXT,
            reply_markup=_admin_commands_keyboard(),
            bot_username=BOT_USERNAME,
        )
        return

    if action == "remindgroup":
        chat_id = _resolve_remind_group_chat_id()
        if chat_id is None:
            await edit_or_send_user(
                update,
                context,
                msg.REMINDGROUP_NO_GROUP,
                reply_markup=_admin_predictions_menu_keyboard(),
                bot_username=BOT_USERNAME,
            )
            return
        text = build_predict_reminder_text()
        try:
            await context.bot.send_message(
                chat_id=chat_id,
                text=text,
                reply_markup=_remind_group_keyboard(),
                disable_web_page_preview=True,
            )
            confirm = msg.REMINDGROUP_SENT
        except Exception as exc:
            logger.exception("remindgroup callback failed for chat %s", chat_id)
            confirm = msg.REMINDGROUP_FAILED.format(error=str(exc))
        await edit_or_send_user(
            update,
            context,
            confirm,
            reply_markup=_admin_predictions_menu_keyboard(),
            bot_username=BOT_USERNAME,
        )
        return

    if action == "photopick":
        await _show_match_table_available(update, context, edit=True)
        return

    if action == "photoarchive":
        await _show_match_table_team_picker(update, context, edit=True)
        return

    if action == "phototeam" and len(parts) >= 3:
        try:
            team_index = int(parts[2])
        except ValueError:
            return
        team = _resolve_league_team(parts[2])
        if not team:
            return
        await _show_match_table_month_picker(update, context, team, team_index)
        return

    if action == "photomonth" and len(parts) >= 4:
        try:
            team_index = int(parts[2])
        except ValueError:
            return
        team = _resolve_league_team(parts[2])
        year_month = parts[3]
        if not team or _match_year_month(f"{year_month}-01") != year_month:
            return
        await _show_match_table_match_picker(
            update,
            context,
            team,
            team_index=team_index,
            year_month=year_month,
        )
        return

    if action == "photo" and len(parts) >= 3:
        try:
            match_id = int(parts[2])
        except ValueError:
            return
        match = db.get_match(match_id)
        if not match:
            await query.answer(msg.MATCH_NOT_FOUND.format(id=match_id), show_alert=True)
            return
        await _send_match_prediction_table(update, context, match)
        return

    if action == "scope" and len(parts) >= 4:
        scope_type = parts[2]
        scope_key = parts[3]
        if scope_type == "team":
            team = _resolve_league_team(scope_key)
            if not team:
                return
            scope_key = team
        _store_admin_scope(context, scope_type, scope_key)
        report = reports.build_prediction_report(scope_type, scope_key)
        summary = reports.report_summary_text(report, max_users=8)
        await edit_or_send_user(
            update,
            context,
            msg.ADMIN_PREDICTIONS_SCOPE_HEADER.format(summary=summary),
            reply_markup=_admin_scope_action_keyboard(),
            bot_username=BOT_USERNAME,
        )
        return

    if action == "view":
        current = _current_admin_scope(context)
        if not current:
            return
        scope_type, scope_key = current
        report = reports.build_prediction_report(scope_type, scope_key)
        text = reports.report_summary_text(report, max_users=20)
        if len(text) > 3900:
            text = text[:3900] + "\n…"
        await edit_or_send_user(
            update,
            context,
            text,
            reply_markup=_admin_scope_action_keyboard(),
            bot_username=BOT_USERNAME,
        )
        return

    if action == "save":
        current = _current_admin_scope(context)
        if not current:
            return
        scope_type, scope_key = current
        report = reports.build_prediction_report(scope_type, scope_key)
        path, saved = reports.save_prediction_export(
            report,
            saved_by_telegram_id=user.id,
        )
        summary = reports.report_summary_text(report, max_users=5)
        await edit_or_send_user(
            update,
            context,
            msg.ADMIN_PREDICTIONS_EXPORT_DONE.format(
                summary=summary,
                filename=path.name,
            ),
            reply_markup=_admin_scope_action_keyboard(),
            bot_username=BOT_USERNAME,
        )
        await _send_admin_report_document(
            update,
            context,
            path,
            msg.ADMIN_PREDICTIONS_FILE_CAPTION.format(label=report.scope_label),
        )
        return

    if action == "saved":
        exports = reports.list_saved_exports()
        if not exports:
            await edit_or_send_user(
                update,
                context,
                msg.ADMIN_PREDICTIONS_SAVED_EMPTY,
                reply_markup=_admin_predictions_menu_keyboard(),
                bot_username=BOT_USERNAME,
            )
            return

        lines = [msg.ADMIN_PREDICTIONS_SAVED_LIST]
        rows: list[list[InlineKeyboardButton]] = []
        for export in exports[:15]:
            saved_at = export.saved_at.replace("T", " ")[:16]
            lines.append(
                msg.ADMIN_PREDICTIONS_SAVED_ROW.format(
                    id=export.id,
                    label=export.scope_label,
                    users=export.user_count,
                    predictions=export.prediction_count,
                    saved_at=saved_at,
                )
            )
            rows.append(
                [
                    InlineKeyboardButton(
                        f"📥 #{export.id} {export.scope_label}",
                        callback_data=f"adminpred:dl:{export.id}",
                    )
                ]
            )
        rows.append(
            [InlineKeyboardButton(msg.ADMIN_PREDICTIONS_BTN_BACK, callback_data="adminpred:menu")]
        )
        await edit_or_send_user(
            update,
            context,
            "\n".join(lines),
            reply_markup=InlineKeyboardMarkup(rows),
            bot_username=BOT_USERNAME,
        )
        return

    if action == "dl" and len(parts) >= 3:
        try:
            export_id = int(parts[2])
        except ValueError:
            return
        export = reports.get_saved_export(export_id)
        if not export:
            return
        path = Path(export.file_path)
        if not path.is_file():
            await edit_or_send_user(
                update,
                context,
                "الملف غير موجود على الخادم.",
                reply_markup=_admin_predictions_menu_keyboard(),
                bot_username=BOT_USERNAME,
            )
            return
        await _send_admin_report_document(
            update,
            context,
            path,
            msg.ADMIN_PREDICTIONS_FILE_CAPTION.format(label=export.scope_label),
        )
        return


async def _resolve_group_chat_id(
    context: ContextTypes.DEFAULT_TYPE,
    group_ref: str,
    *,
    update: Update | None = None,
) -> int | None:
    raw = group_ref.strip()
    if raw.lstrip("-").isdigit():
        return int(raw)

    slug = raw
    if "t.me/" in raw:
        slug = raw.rsplit("/", 1)[-1].strip().lstrip("+")

    key = slug.lstrip("@").lower()

    env_ids = {
        ALKORAM3NA_GROUP_USERNAME: ALKORAM3NA_GROUP_CHAT_ID,
        "alkora": ALKORAM3NA_GROUP_CHAT_ID,
        "الكورة_معنا": ALKORAM3NA_GROUP_CHAT_ID,
    }
    configured = env_ids.get(key, "")
    if configured.lstrip("-").isdigit():
        return int(configured)

    if update and is_group_chat(update) and update.effective_chat:
        title = (update.effective_chat.title or "").lower()
        for canonical, hints in GROUP_TITLE_HINTS.items():
            if key == canonical or key in hints or any(h in title for h in hints):
                return update.effective_chat.id

    try:
        chat = await context.bot.get_chat(f"@{key}")
        return chat.id
    except Exception:
        return None


async def _apply_group_points_load(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    *,
    group_key: str,
    as_total: bool,
) -> None:
    standings = PREDEFINED_GROUP_STANDINGS.get(group_key)
    if not standings:
        await reply_to_user(
            update, context, msg.SETGROUPPOINTS_USAGE, bot_username=BOT_USERNAME
        )
        return

    chat_id = await _resolve_group_chat_id(context, group_key, update=update)
    if chat_id is None:
        await reply_to_user(
            update,
            context,
            msg.SETGROUPPOINTS_GROUP_NOT_FOUND,
            bot_username=BOT_USERNAME,
        )
        return

    if as_total:
        applied, not_found = db.bulk_set_group_manual_points_for_total(
            chat_id, standings
        )
    else:
        applied, not_found = db.bulk_set_group_manual_points(chat_id, standings)
    from prediction_persistence import clear_groups_cleared_flag

    clear_groups_cleared_flag()
    lines = [
        msg.SETGROUPPOINTS_LOAD_DONE.format(
            group=group_key,
            applied_count=len(applied),
            missing_count=len(not_found),
        )
    ]
    if applied:
        lines.append("\n✅:")
        lines.extend(msg.SETGROUPPOINTS_APPLIED_ROW.format(line=line) for line in applied)
    if not_found:
        lines.append("\n❌ لم يُعثر عليهم (يجب /start أولاً):")
        lines.extend(msg.SETGROUPPOINTS_MISSING_ROW.format(ref=ref) for ref in not_found)
    lines.append(f"\n{msg.SETGROUPPOINTS_NOTE}")
    await reply_to_user(update, context, "\n".join(lines), bot_username=BOT_USERNAME)


def _format_user_label(user: db.User) -> str:
    name = user.display_name
    if user.username:
        name += f" (@{user.username})"
    return name


async def userpoints_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    if not context.args:
        await reply_to_user(
            update, context, msg.SETGROUPPOINTS_USAGE, bot_username=BOT_USERNAME
        )
        return

    target = db.ensure_user_ref(context.args[0])
    if not target:
        await reply_to_user(
            update, context, msg.SETGROUPPOINTS_USER_NOT_FOUND, bot_username=BOT_USERNAME
        )
        return

    breakdown = db.get_user_points_breakdown(target.id)
    await reply_to_user(
        update,
        context,
        msg.USERPOINTS_BREAKDOWN.format(name=_format_user_label(target), **breakdown),
        bot_username=BOT_USERNAME,
    )


async def set_group_points_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    if not context.args:
        await reply_to_user(
            update, context, msg.SETGROUPPOINTS_USAGE, bot_username=BOT_USERNAME
        )
        return

    args = list(context.args)
    mode = "base"
    if args[0].lower() in {"total", "add"}:
        mode = args[0].lower()
        args = args[1:]

    if args and args[0].lower() in {"load", "loadtotal"}:
        group_key = args[1].lower() if len(args) > 1 else ALKORAM3NA_GROUP_USERNAME
        await _apply_group_points_load(
            update,
            context,
            group_key=group_key,
            as_total=args[0].lower() == "loadtotal",
        )
        return

    group_ref: str
    user_ref: str

    if len(args) == 2:
        group_ref = ALKORAM3NA_GROUP_USERNAME
        user_ref = args[0]
        points_str = args[1]
    elif len(args) >= 3:
        group_ref = args[0]
        user_ref = args[1]
        points_str = args[2]
    else:
        await reply_to_user(
            update, context, msg.SETGROUPPOINTS_USAGE, bot_username=BOT_USERNAME
        )
        return

    try:
        points = int(points_str)
    except ValueError:
        await reply_to_user(
            update, context, msg.SCORES_MUST_BE_NUMBERS, bot_username=BOT_USERNAME
        )
        return

    chat_id = await _resolve_group_chat_id(context, group_ref, update=update)
    if chat_id is None:
        await reply_to_user(
            update,
            context,
            msg.SETGROUPPOINTS_GROUP_NOT_FOUND,
            bot_username=BOT_USERNAME,
        )
        return

    target = db.ensure_user_ref(user_ref)
    if not target:
        await reply_to_user(
            update, context, msg.SETGROUPPOINTS_USER_NOT_FOUND, bot_username=BOT_USERNAME
        )
        return

    if mode == "total":
        db.set_group_manual_points_for_total(chat_id, target.id, points)
    elif mode == "add":
        db.add_group_manual_points(chat_id, target.id, points)
    else:
        db.set_group_manual_points(chat_id, target.id, points)

    from prediction_persistence import clear_groups_cleared_flag

    clear_groups_cleared_flag()
    group_label = group_ref.lstrip("@")
    name = _format_user_label(target)
    breakdown = db.get_user_points_breakdown(target.id)

    if mode == "total":
        text = msg.SETPOINTS_TOTAL_DONE.format(
            name=name,
            total=breakdown["total"],
            group=group_label,
            manual_base=breakdown["manual_base"],
            prediction_points=breakdown["prediction_points"],
        )
    elif mode == "add":
        text = msg.SETPOINTS_ADD_DONE.format(
            name=name,
            delta=points,
            manual_base=breakdown["manual_base"],
            prediction_points=breakdown["prediction_points"],
            total=breakdown["total"],
        )
    else:
        text = msg.SETGROUPPOINTS_ONE_DONE.format(
            name=name,
            points=points,
            group=group_label,
            prediction_points=breakdown["prediction_points"],
            total=breakdown["total"],
        )

    await reply_to_user(update, context, text, bot_username=BOT_USERNAME)


async def backup_predictions_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    from prediction_backup import backup_predictions, count_predictions

    path = backup_predictions(force=True)
    if not path:
        await reply_to_user(
            update,
            context,
            msg.RESTORE_PREDICTIONS_EMPTY,
            bot_username=BOT_USERNAME,
        )
        return

    await reply_to_user(
        update,
        context,
        msg.BACKUP_PREDICTIONS_DONE.format(
            count=count_predictions(),
            filename=path.name,
        ),
        bot_username=BOT_USERNAME,
    )


async def clear_groups_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    if not context.args or context.args[0].lower() != "confirm":
        await reply_to_user(
            update, context, msg.CLEAR_GROUPS_CONFIRM, bot_username=BOT_USERNAME
        )
        return

    result = db.clear_all_groups()
    await reply_to_user(
        update,
        context,
        msg.CLEAR_GROUPS_DONE.format(
            group_members=int(result.get("group_members", 0) or 0),
            active_groups_cleared=int(result.get("active_groups_cleared", 0) or 0),
        ),
        bot_username=BOT_USERNAME,
    )


async def reset_points_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    if not context.args or context.args[0].lower() != "confirm":
        await reply_to_user(
            update, context, msg.RESET_POINTS_CONFIRM, bot_username=BOT_USERNAME
        )
        return

    result = db.reset_all_user_points()
    await reply_to_user(
        update,
        context,
        msg.RESET_POINTS_DONE.format(
            users_zeroed=int(result.get("users_zeroed", 0) or 0),
            prediction_scores_cleared=int(
                result.get("prediction_scores_cleared", 0) or 0
            ),
        ),
        bot_username=BOT_USERNAME,
    )


async def clear_userdata_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    if not context.args or context.args[0].lower() != "confirm":
        await reply_to_user(
            update, context, msg.CLEAR_USERDATA_CONFIRM, bot_username=BOT_USERNAME
        )
        return

    result = db.factory_reset_to_fresh_launch()
    seeded = int(result.get("seeded", 0) or 0)
    await reply_to_user(
        update,
        context,
        msg.CLEAR_USERDATA_DONE.format(
            users=int(result.get("users", 0) or 0),
            predictions=int(result.get("predictions", 0) or 0),
            group_members=int(result.get("group_members", 0) or 0),
            manual_points=int(result.get("group_manual_points", 0) or 0),
            matches=int(result.get("matches", 0) or 0),
            seeded=seeded,
        ),
        bot_username=BOT_USERNAME,
    )


async def restore_predictions_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    import tempfile

    from prediction_backup import best_backup_path, restore_predictions_from_file
    from prediction_persistence import (
        ARCHIVE_PATH,
        clear_factory_reset_pending,
        restore_from_archive,
        update_highwater_mark,
    )

    restored = 0
    skipped_total = 0
    upload_path: Path | None = None

    message = update.effective_message
    reply_doc = message.reply_to_message.document if message and message.reply_to_message else None
    attached_doc = message.document if message else None
    doc = reply_doc or attached_doc

    if doc:
        try:
            tg_file = await context.bot.get_file(doc.file_id)
            suffix = Path(doc.file_name or "backup.json").suffix or ".json"
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
                upload_path = Path(handle.name)
            await tg_file.download_to_drive(custom_path=str(upload_path))
            merged, skipped_total = restore_predictions_from_file(
                upload_path, only_if_empty=False
            )
            restored += merged
        except Exception:
            await reply_to_user(
                update,
                context,
                msg.RESTORE_PREDICTIONS_FILE_FAILED,
                bot_username=BOT_USERNAME,
            )
            return
        finally:
            if upload_path:
                upload_path.unlink(missing_ok=True)
    else:
        restored = restore_from_archive()
        path = best_backup_path()
        if path:
            merged, skipped_total = restore_predictions_from_file(path, only_if_empty=False)
            restored += merged

    update_highwater_mark()
    clear_factory_reset_pending()
    if restored == 0 and not doc and not best_backup_path() and not ARCHIVE_PATH.is_file():
        await reply_to_user(
            update,
            context,
            msg.RESTORE_PREDICTIONS_EMPTY,
            bot_username=BOT_USERNAME,
        )
        return

    db.recalculate_all_prediction_points()
    await reply_to_user(
        update,
        context,
        msg.RESTORE_PREDICTIONS_DONE.format(restored=restored, skipped=skipped_total),
        bot_username=BOT_USERNAME,
    )


async def import_excel_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    import tempfile

    from excel_import import (
        IMPORTS_DIR,
        import_all_excel_sources,
        import_predictions_from_excel,
    )

    message = update.effective_message
    reply_doc = message.reply_to_message.document if message and message.reply_to_message else None
    attached_doc = message.document if message else None
    doc = reply_doc or attached_doc

    if doc:
        if not (doc.file_name or "").lower().endswith(".xlsx"):
            await reply_to_user(
                update,
                context,
                msg.IMPORT_EXCEL_USAGE,
                bot_username=BOT_USERNAME,
            )
            return
        try:
            IMPORTS_DIR.mkdir(parents=True, exist_ok=True)
            tg_file = await context.bot.get_file(doc.file_id)
            dest = IMPORTS_DIR / (doc.file_name or "import.xlsx")
            await tg_file.download_to_drive(custom_path=str(dest))
            result = import_predictions_from_excel(dest)
            from excel_import import apply_predefined_group_standings

            applied, missing = apply_predefined_group_standings()
            result.group_points_applied = applied
            result.group_points_missing = missing
            db.recalculate_all_prediction_points()
        except Exception:
            await reply_to_user(
                update,
                context,
                msg.IMPORT_EXCEL_FILE_FAILED,
                bot_username=BOT_USERNAME,
            )
            return
    else:
        result = import_all_excel_sources()
        if not result.files_read:
            await reply_to_user(
                update,
                context,
                msg.IMPORT_EXCEL_EMPTY,
                bot_username=BOT_USERNAME,
            )
            return

    lines = [
        msg.IMPORT_EXCEL_DONE.format(
            merged=result.merged,
            results_imported=result.results_imported,
            points_updated=result.points_updated,
            skipped=result.skipped,
            group_points=result.group_points_applied,
            files=", ".join(result.files_read) or "—",
        )
    ]
    if result.users_not_found:
        lines.append(
            msg.IMPORT_EXCEL_USERS_MISSING.format(
                users=", ".join(result.users_not_found[:10])
            )
        )
    if result.matches_not_found:
        lines.append(
            msg.IMPORT_EXCEL_MATCHES_MISSING.format(
                matches=", ".join(result.matches_not_found[:5])
            )
        )

    await reply_to_user(
        update,
        context,
        "\n".join(lines),
        bot_username=BOT_USERNAME,
    )


async def load_worldcup_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    stats = db.seed_world_cup_matches()
    db.backfill_match_kickoff_times()
    db.sync_match_open_flags()
    open_count = db.count_matches(open_only=True)
    await reply_to_user(
        update,
        context,
        msg.WORLDCUP_LOADED.format(
            added=stats["added"],
            skipped=stats["skipped"],
            closed=stats["closed"],
            open=open_count,
        ),
        bot_username=BOT_USERNAME,
    )


async def load_season_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await reply_to_user(
            update, context, msg.ADMIN_ONLY, bot_username=BOT_USERNAME
        )
        return

    if not context.args or context.args[0].lower() != "confirm":
        await reply_to_user(
            update, context, msg.LEAGUE_SEASON_CONFIRM, bot_username=BOT_USERNAME
        )
        return

    result = db.reset_to_league_season()
    open_count = db.count_matches(open_only=True)
    await reply_to_user(
        update,
        context,
        msg.LEAGUE_SEASON_DONE.format(
            predictions_cleared=int(result.get("predictions_cleared", 0) or 0),
            matches_cleared=int(result.get("matches_cleared", 0) or 0),
            users_zeroed=int(result.get("users_zeroed", 0) or 0),
            seeded=int(result.get("seeded", 0) or 0),
            open=open_count,
        ),
        bot_username=BOT_USERNAME,
    )

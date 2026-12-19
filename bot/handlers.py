from __future__ import annotations

import asyncio
import csv
import hashlib
import html
import io
import logging
import re
import secrets
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PIL import Image
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultArticle,
    InputTextMessageContent,
    KeyboardButton,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from .achievements import all_earned, newly_unlocked, progress_line
from .card import render_day_card
from .chart import render_calorie_chart
from .formatting import (
    MEAL_EMOJI,
    fmt_num,
    macros_line,
    meal_title,
    ordered_entries,
    plural_days,
    target_status,
    time_hhmm,
    today_text,
    week_text,
)
from .i18n import lang_of, t
from .nutrition import (
    Food,
    FoodItem,
    _normalize,
    fuzzy_best,
    is_mixed_dish,
    local_search,
    local_search_scored,
    parse_correction,
    parse_food_items,
    resolve_grams,
    scale_nutrients,
)
from .storage import Storage

logger = logging.getLogger("kbju_bot")

PORTION_CHOICES = (200, 250, 300, 400, 500)
WATER_TARGET_FALLBACK = 8

QUICK_TEXT_ACTIONS = {
    "итог дня": "today",
    "сегодня": "today",
    "today": "today",
    "summary": "today",
    "вода": "water",
    "стакан воды": "water",
    "water": "water",
    "статистика": "stats",
    "stats": "stats",
    "повторить вчера": "repeat",
    "повтор": "repeat",
    "repeat": "repeat",
    "помощь": "help",
    "help": "help",
    "еще": "more",
    "ещё": "more",
    "меню": "more",
    "more": "more",
    "menu": "more",
    "график": "chart",
    "chart": "chart",
    "сброс": "reset",
    "сбросить": "reset",
    "очистить": "reset",
    "очистить дневник": "reset",
    "удали всё": "reset",
    "удалить всё": "reset",
    "clear": "reset",
    "reset": "reset",
}

# Setup wizard (P0): Mifflin-St Jeor + activity/goal multipliers.
SETUP_ACTIVITY = {"sedentary": 1.2, "light": 1.375, "moderate": 1.55, "high": 1.725}
SETUP_GOAL = {"cut": 0.85, "keep": 1.0, "gain": 1.1}
SETUP_AGE_RANGE = (10, 100)
SETUP_HEIGHT_RANGE = (100.0, 250.0)
SETUP_WEIGHT_RANGE = (20.0, 300.0)
SETUP_TTL_SECONDS = 1800.0

# Per-user catalog rate limit (P2): OFF searches per minute.
SEARCH_RATE_LIMIT = 8
SEARCH_RATE_WINDOW = 60.0


def _user_id(update: Update) -> int:
    return update.effective_user.id


def _lang(user: dict) -> str:
    return lang_of(user)


def _local_date(user: dict) -> str:
    """Today in the user's timezone straight from an already-loaded row (no extra DB read)."""
    return datetime.now(ZoneInfo(user["timezone"])).date().isoformat()


def build_main_keyboard(lang: str = "ru") -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton(t("btn.today", lang)), KeyboardButton(t("btn.water", lang))],
            [KeyboardButton(t("btn.stats", lang)), KeyboardButton(t("btn.repeat", lang))],
            [KeyboardButton(t("btn.help", lang)), KeyboardButton(t("btn.more", lang))],
        ],
        resize_keyboard=True,
    )


def build_today_keyboard(storage: Storage, user_id: int, lang: str = "ru") -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(t("btn.plus1", lang), callback_data="water:1"),
            InlineKeyboardButton(t("btn.minus1", lang), callback_data="water:-1"),
        ]
    ]
    recent = [name for name in storage.recent_names(user_id, 3) if len(f"again:{name}".encode()) <= 64]
    if recent:
        rows.append([InlineKeyboardButton(f"🔁 {name[:18]}", callback_data=f"again:{name}") for name in recent])
    # Frequent staples (by all-time count) that are not already in the 🔁 row.
    frequent = [
        name
        for name, _count in storage.frequent_foods(user_id, 8)
        if name not in recent and len(f"again:{name}".encode()) <= 64
    ][:3]
    if frequent:
        rows.append([InlineKeyboardButton(f"🍽 {name[:16]}", callback_data=f"again:{name}") for name in frequent])
    rows.append([InlineKeyboardButton(t("btn.repeat", lang), callback_data="repeat:ask")])
    return InlineKeyboardMarkup(rows)


def _stats_keyboard(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(t("btn.d7", lang), callback_data="stats:7"),
                InlineKeyboardButton(t("btn.d30", lang), callback_data="stats:30"),
            ]
        ]
    )


# ---------------------------------------------------------------- commands


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    storage.ensure_user(user_id)
    user = storage.get_user(user_id)
    lang = _lang(user)
    await update.effective_message.reply_text(
        t("welcome", lang), parse_mode="HTML", reply_markup=build_main_keyboard(lang)
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    lang = _lang(storage.get_user(_user_id(update)))
    await update.effective_message.reply_text(t("help", lang), parse_mode="HTML")


async def show_today(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    entries, _ = storage.today(user_id)
    user = storage.get_user(user_id)
    lang = _lang(user)
    water = storage.get_water(user_id, _local_date(user))
    streak = storage.streak_days(user_id)
    text = today_text(entries, user, water, streak, lang=lang)
    if not user.get("reminder_time"):
        text += t("ok.reminder_hint", lang)
    await update.effective_message.reply_text(
        text, parse_mode="HTML", reply_markup=build_today_keyboard(storage, user_id, lang)
    )


async def undo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    entry = storage.undo_today(user_id)
    if entry is None:
        await update.effective_message.reply_text(t("error.no_entries_today", lang))
        return
    await update.effective_message.reply_text(
        t("ok.deleted", lang, name=html.escape(entry.name), grams=fmt_num(entry.grams)), parse_mode="HTML"
    )


def _undo_keyboard(lang: str) -> InlineKeyboardMarkup:
    """↩️ button attached under a log message: removes today's last entry."""
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(t("btn.undo", lang), callback_data="undo:last")]]
    )


async def undo_last(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """↩️ inline button: undo today's last entry right from the log message."""
    query = update.callback_query
    storage: Storage = context.application.bot_data["storage"]
    user_id = query.from_user.id
    user = storage.get_user(user_id)
    lang = _lang(user)
    entry = storage.undo_today(user_id)
    if entry is None:
        await query.answer(t("error.no_entries_today", lang))
        return
    await query.answer()
    try:
        await query.edit_message_text(
            t("ok.undone", lang, name=html.escape(entry.name), grams=fmt_num(entry.grams)),
            parse_mode="HTML",
        )
    except TelegramError:
        pass


def _remember_batch(context: ContextTypes.DEFAULT_TYPE, user_id: int, entry_ids: list[int]) -> str:
    """Store entry ids of one log message so ↩️ can undo the whole batch (1h TTL)."""
    key = secrets.token_hex(3)
    batches = context.application.bot_data.setdefault("undo_batches", {})
    now = time.time()
    for batch_key, batch in list(batches.items()):
        if now - batch.get("created_at", 0) > 3600:
            batches.pop(batch_key, None)
    batches[(user_id, key)] = {"ids": entry_ids, "created_at": now}
    return key


def _batch_undo_keyboard(
    context: ContextTypes.DEFAULT_TYPE, user_id: int, entry_ids: list[int], lang: str
) -> InlineKeyboardMarkup:
    if len(entry_ids) <= 1:
        return _undo_keyboard(lang)
    key = _remember_batch(context, user_id, entry_ids)
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(t("btn.undo_batch", lang), callback_data=f"undob:{key}")]]
    )


async def undo_batch(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """↩️ «Отменить всё»: removes every entry logged in that message."""
    query = update.callback_query
    storage: Storage = context.application.bot_data["storage"]
    user_id = query.from_user.id
    lang = _lang(storage.get_user(user_id))
    key = query.data.split(":", 1)[1] if ":" in query.data else ""
    batches = context.application.bot_data.setdefault("undo_batches", {})
    batch = batches.pop((user_id, key), None)
    if not batch:
        await query.answer(t("ok.undo_expired", lang))
        return
    deleted = sum(1 for entry_id in batch["ids"] if storage.delete_entry(user_id, entry_id))
    await query.answer()
    try:
        await query.edit_message_text(t("ok.undone_batch", lang, n=deleted))
    except TelegramError:
        pass


async def reset_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/reset — wipe the diary (food only or everything) with an inline confirmation."""
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    keyboard = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(t("btn.reset", lang), callback_data="reset:entries")],
            [InlineKeyboardButton(t("btn.reset_all", lang), callback_data="reset:all")],
            [InlineKeyboardButton(t("btn.no", lang), callback_data="reset:cancel")],
        ]
    )
    await update.effective_message.reply_text(t("ok.reset_ask", lang), reply_markup=keyboard)


async def reset_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Inline confirmation for /reset: reset:entries | reset:all | reset:cancel."""
    query = update.callback_query
    storage: Storage = context.application.bot_data["storage"]
    user_id = query.from_user.id
    user = storage.get_user(user_id)
    lang = _lang(user)
    action = query.data.split(":", 1)[1] if ":" in query.data else "cancel"
    if action == "cancel":
        await query.answer()
        await query.edit_message_text(t("ok.reset_cancelled", lang))
        return
    if action not in {"entries", "all"}:
        await query.answer()
        return
    await query.answer()
    counts = storage.reset_user(user_id, scope=action)
    if action == "all":
        text = t(
            "ok.reset_done_all",
            lang,
            food=counts.get("food", 0),
            water=counts.get("water", 0),
            weight=counts.get("weight", 0),
            recipes=counts.get("recipes", 0),
            aliases=counts.get("aliases", 0),
        )
    else:
        text = t("ok.reset_done", lang, n=counts.get("food", 0))
    try:
        await query.edit_message_text(text)
    except TelegramError:
        pass


async def delete_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    if len(context.args) != 1 or not context.args[0].isdigit():
        await update.effective_message.reply_text(t("error.delete_format", lang))
        return
    entries, _ = storage.today(user_id)
    ordered = ordered_entries(entries)
    index = int(context.args[0])
    if not 1 <= index <= len(ordered):
        await update.effective_message.reply_text(t("error.not_found_number", lang, index=index))
        return
    entry = ordered[index - 1]
    storage.delete_entry(user_id, entry.id)
    await update.effective_message.reply_text(t("ok.delete", lang, name=html.escape(entry.name), grams=fmt_num(entry.grams)), parse_mode="HTML")


async def edit_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    if len(context.args) != 2 or not context.args[0].isdigit():
        await update.effective_message.reply_text(t("error.edit_format", lang))
        return
    try:
        new_grams = float(context.args[1].replace(",", "."))
        if new_grams <= 0 or new_grams > 50000:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text(t("error.grams_positive", lang))
        return
    entries, _ = storage.today(user_id)
    ordered = ordered_entries(entries)
    index = int(context.args[0])
    if not 1 <= index <= len(ordered):
        await update.effective_message.reply_text(t("error.not_found_number", lang, index=index))
        return
    entry = ordered[index - 1]
    factor = new_grams / entry.grams if entry.grams else 1
    nutrients = tuple(round(value * factor, 1) for value in (entry.kcal, entry.protein, entry.fat, entry.carbs))
    updated = storage.update_entry(user_id, entry.id, new_grams, nutrients)
    await update.effective_message.reply_text(
        t(
            "ok.edit",
            lang,
            name=html.escape(updated.name),
            new=fmt_num(new_grams),
            old=fmt_num(entry.grams),
            macros=macros_line(*nutrients, lang),
            status=_day_status(storage, user_id, lang, user),
        ),
        parse_mode="HTML",
    )


async def set_target(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    lang = _lang(storage.get_user(_user_id(update)))
    if len(context.args) != 4:
        await update.effective_message.reply_text(t("error.target_format", lang))
        return
    try:
        values = [float(value.replace(",", ".")) for value in context.args]
        if any(value <= 0 or value > 100000 for value in values):
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text(t("error.target_numbers", lang))
        return
    storage.set_targets(_user_id(update), *values)
    await update.effective_message.reply_text(t("ok.target_saved", lang))


async def reminder(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    if len(context.args) != 1:
        if user["reminder_time"]:
            await update.effective_message.reply_text(t("ok.reminder_status_on", lang, time=user["reminder_time"]))
        else:
            await update.effective_message.reply_text(t("ok.reminder_status_off", lang))
        return
    value = context.args[0].lower()
    if value in {"off", "выкл", "выключить"}:
        storage.set_reminder(user_id, None)
        await update.effective_message.reply_text(t("ok.reminder_off", lang))
        return
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        await update.effective_message.reply_text(t("error.reminder_format", lang))
        return
    storage.set_reminder(user_id, value)
    await update.effective_message.reply_text(t("ok.reminder_on", lang, time=value, tz=user["timezone"]))


async def waterreminder_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """P1: daytime water reminder — /waterreminder 13:00 | off | (status)."""
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    if not context.args:
        if user.get("water_reminder"):
            lines = [t("ok.water_reminder_on", lang, time=user["water_reminder"])]
        else:
            lines = [t("ok.water_reminder_off", lang), t("fmt.water_reminder_hint", lang)]
        await update.effective_message.reply_text("\n".join(lines))
        return
    value = context.args[0].lower()
    if value in {"off", "выкл", "выключить"}:
        storage.set_water_reminder(user_id, None)
        await update.effective_message.reply_text(t("ok.water_reminder_off", lang))
        return
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        await update.effective_message.reply_text(t("error.waterreminder_format", lang))
        return
    storage.set_water_reminder(user_id, value)
    await update.effective_message.reply_text(t("ok.water_reminder_on", lang, time=value))


async def report_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    if not context.args:
        key = "ok.report_status_on" if storage.get_user(user_id)["weekly_report"] else "ok.report_status_off"
        await update.effective_message.reply_text(t(key, lang))
        return
    value = context.args[0].lower()
    if value in {"on", "вкл", "включить"}:
        storage.set_report(user_id, True)
        await update.effective_message.reply_text(t("ok.report_on", lang))
    elif value in {"off", "выкл", "выключить"}:
        storage.set_report(user_id, False)
        await update.effective_message.reply_text(t("ok.report_off", lang))
    else:
        await update.effective_message.reply_text(t("ok.report_format", lang))


async def set_timezone(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    if len(context.args) != 1:
        await update.effective_message.reply_text(t("ok.zone_show", lang, name=storage.get_user(user_id)["timezone"]))
        return
    name = context.args[0]
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        await update.effective_message.reply_text(t("error.zone_not_found", lang))
        return
    storage.set_timezone(user_id, name)
    await update.effective_message.reply_text(t("ok.timezone", lang, name=name))


async def lang_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """P1: /lang ru | en — switches the interface language."""
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    if not context.args or context.args[0].lower() not in {"ru", "en"}:
        user = storage.get_user(user_id)
        lang = _lang(user)
        await update.effective_message.reply_text(t("ok.lang_format", lang))
        return
    value = context.args[0].lower()
    storage.set_lang(user_id, value)
    await update.effective_message.reply_text(t("ok.lang_ru" if value == "ru" else "ok.lang_en", value))


async def breakfast_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    args = [arg.lower() for arg in context.args]
    if args and args[0] in {"clear", "удалить", "очистить"}:
        storage.clear_breakfast(user_id)
        await update.effective_message.reply_text(t("ok.breakfast_cleared", lang))
        return
    if args and args[0] in {"save", "сохранить", "запомнить"}:
        await _save_breakfast(update, context)
        return
    items = storage.get_breakfast(user_id)
    if not items:
        await update.effective_message.reply_text(t("ok.breakfast_show_empty", lang))
        return
    lines = [t("ok.breakfast_list", lang)]
    for item in items:
        lines.append(t("ok.list_item", lang, name=html.escape(item.name), grams=fmt_num(item.grams), kcal=fmt_num(item.kcal)))
    lines.append(t("ok.breakfast_eat_hint", lang))
    await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML")


async def _save_breakfast(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    entries, _ = storage.today(user_id)
    if not entries:
        await update.effective_message.reply_text(t("ok.breakfast_empty", lang))
        return
    storage.save_breakfast(user_id, entries)
    lines = [t("ok.breakfast_saved", lang, count=len(entries))]
    for entry in entries:
        lines.append(t("ok.list_item_short", lang, name=html.escape(entry.name), grams=fmt_num(entry.grams)))
    lines.append(t("ok.breakfast_hint", lang))
    await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML")


async def _log_breakfast(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    items = storage.get_breakfast(user_id)
    if not items:
        await update.effective_message.reply_text(t("ok.breakfast_none", lang))
        return
    lines = [t("ok.breakfast_logged", lang)]
    logged_ids: list[int] = []
    for item in items:
        entry = storage.add_entry(
            user_id, item.name, item.grams, (item.kcal, item.protein, item.fat, item.carbs), meal="завтрак"
        )
        logged_ids.append(entry.id)
        lines.append(t("ok.list_item", lang, name=html.escape(item.name), grams=fmt_num(item.grams), kcal=fmt_num(item.kcal)))
    lines.append(_day_status(storage, user_id, lang, user))
    lines.append(_achievements_note(storage, user_id, lang))
    await update.effective_message.reply_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=_batch_undo_keyboard(context, user_id, logged_ids, lang),
    )


async def frequent_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    rows = storage.frequent_foods(user_id)
    if not rows:
        await update.effective_message.reply_text(t("ok.frequent_empty", lang))
        return
    lines = [t("ok.frequent", lang)]
    for name, count in rows:
        lines.append(t("ok.frequent_item", lang, name=html.escape(name), count=count))
    await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML")


# ---------------------------------------------- stats / water / weight / card


def _build_stats_text(storage: Storage, user_id: int, days: int = 7, lang: str | None = None) -> str:
    user = storage.get_user(user_id)
    lang = lang or _lang(user)
    today_date = date.fromisoformat(_local_date(user))
    dates = [(today_date - timedelta(days=offset)).isoformat() for offset in range(days - 1, -1, -1)]
    daily = storage.daily_totals(user_id, dates[0])
    previous_start = (today_date - timedelta(days=2 * days - 1)).isoformat()
    previous_all = storage.daily_totals(user_id, previous_start)
    previous = {iso: value for iso, value in previous_all.items() if iso < dates[0]}
    streak = storage.streak_days(user_id)
    water = storage.water_range(user_id, dates[0])
    weight = storage.weight_range(user_id, dates[0])
    text = week_text(
        daily,
        dates,
        user.get("target_kcal"),
        streak,
        water,
        weight=weight,
        water_target=user.get("water_target") or WATER_TARGET_FALLBACK,
        previous_daily=previous,
        show_bars=days == 7,
        lang=lang,
    )
    return text + "\n" + progress_line(storage, user_id, lang)


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    days = 7
    if context.args and context.args[0].lower() in {"30", "month", "месяц", "мес"}:
        days = 30
    await update.effective_message.reply_text(
        _build_stats_text(storage, user_id, days=days, lang=lang),
        parse_mode="HTML",
        reply_markup=_stats_keyboard(lang),
    )


async def stats_view(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """P2: /stats ▶️ buttons — switch the period in place."""
    query = update.callback_query
    await query.answer()
    storage: Storage = context.application.bot_data["storage"]
    user_id = query.from_user.id
    user = storage.get_user(user_id)
    lang = _lang(user)
    try:
        days = int(query.data.split(":")[1])
    except (IndexError, ValueError):
        days = 7
    if days not in (7, 30):
        days = 7
    await query.edit_message_text(
        _build_stats_text(storage, user_id, days=days, lang=lang),
        parse_mode="HTML",
        reply_markup=_stats_keyboard(lang),
    )


async def _water_add(update: Update, context: ContextTypes.DEFAULT_TYPE, delta: int) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    day = _local_date(user)
    glasses = storage.add_water(user_id, day, delta)
    target = user.get("water_target") or WATER_TARGET_FALLBACK
    note = _achievements_note(storage, user_id, lang)
    hint = "" if user.get("water_reminder") else "\n" + t("fmt.water_reminder_hint", lang)
    await update.effective_message.reply_text(
        t("ok.water_added", lang, glasses=fmt_num(glasses), target=target, badges=note) + hint,
        parse_mode="HTML",
        reply_markup=build_main_keyboard(lang),
    )


async def water_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    day = _local_date(user)
    if not context.args:
        await _water_add(update, context, 1)
        return
    arg = context.args[0].lower()
    if arg in {"сброс", "reset", "0"}:
        glasses = storage.set_water(user_id, day, 0)
    else:
        try:
            value = int(arg)
        except ValueError:
            await update.effective_message.reply_text(t("error.water_format", lang))
            return
        if not 0 <= value <= 50:
            await update.effective_message.reply_text(t("error.water_range", lang))
            return
        glasses = storage.set_water(user_id, day, value)
    target = user.get("water_target") or WATER_TARGET_FALLBACK
    await update.effective_message.reply_text(t("ok.water_set", lang, glasses=fmt_num(glasses), target=target))


async def waterlimit_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    current = storage.get_user(user_id).get("water_target") or WATER_TARGET_FALLBACK
    if not context.args:
        await update.effective_message.reply_text(t("ok.waterlimit_show", lang, target=current))
        return
    try:
        value = int(context.args[0])
    except ValueError:
        await update.effective_message.reply_text(t("error.waterlimit_format", lang))
        return
    if not 1 <= value <= 30:
        await update.effective_message.reply_text(t("error.waterlimit_format", lang))
        return
    target = storage.set_water_target(user_id, value)
    await update.effective_message.reply_text(t("ok.waterlimit", lang, target=target))


async def quick_water(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    storage: Storage = context.application.bot_data["storage"]
    user_id = query.from_user.id
    user = storage.get_user(user_id)
    lang = _lang(user)
    delta = int(query.data.split(":")[1])
    day = _local_date(user)
    glasses = storage.add_water(user_id, day, delta)
    target = user.get("water_target") or WATER_TARGET_FALLBACK
    await query.answer(f"💧 {fmt_num(glasses)}/{target}")
    entries, _ = storage.today(user_id)
    streak = storage.streak_days(user_id)
    text = today_text(entries, user, glasses, streak, lang=lang)
    try:
        await query.edit_message_text(
            text, parse_mode="HTML", reply_markup=build_today_keyboard(storage, user_id, lang)
        )
    except TelegramError:
        pass  # content unchanged (e.g. -1 at zero glasses)


async def weight_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    if not context.args:
        latest = storage.latest_weight(user_id)
        if latest:
            await update.effective_message.reply_text(t("ok.weight_show", lang, weight=fmt_num(latest[0]), day=latest[1]))
        else:
            await update.effective_message.reply_text(t("ok.weight_empty", lang))
        return
    raw = context.args[0].replace(",", ".")
    try:
        weight = float(raw)
        if not 20 <= weight <= 300:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text(t("error.weight_range", lang))
        return
    previous = storage.latest_weight(user_id)
    day = storage.set_weight(user_id, weight)
    lines = [t("ok.weight_logged", lang, weight=fmt_num(weight), day=day)]
    if previous and previous[1] != day:
        delta = round(weight - previous[0], 1)
        sign = "+" if delta > 0 else ""
        lines.append(t("ok.weight_before", lang, weight=fmt_num(previous[0]), day=previous[1], sign=sign, delta=fmt_num(delta)))
    lines.append(_achievements_note(storage, user_id, lang))
    await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML")


async def card_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    entries, totals = storage.today(user_id)
    if not entries:
        user = storage.get_user(user_id)
        lang = _lang(user)
        await update.effective_message.reply_text(t("ok.card_empty", lang))
        return
    user = storage.get_user(user_id)
    lang = _lang(user)
    day = _local_date(user)
    water_target = user.get("water_target") or WATER_TARGET_FALLBACK
    water = storage.get_water(user_id, day)
    streak = storage.streak_days(user_id)
    latest_weight = storage.latest_weight(user_id)
    badges = len(all_earned(storage, user_id, lang))
    display = [(entry.name, entry.grams) for entry in ordered_entries(entries)]
    payload = render_day_card(
        day=day,
        totals=totals,
        target=user.get("target_kcal"),
        entries=display,
        water=(water, water_target),
        streak=streak,
        weight=latest_weight[0] if latest_weight else None,
        badges=badges,
        lang=lang,
    )
    await update.effective_message.reply_photo(
        photo=io.BytesIO(payload),
        caption=t("ok.card_caption", lang),
    )


async def backup_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    payload = storage.dump_json(user_id).encode("utf-8")
    document = io.BytesIO(payload)
    document.name = f"kbju_backup_{storage.local_date(user_id)}.json"
    await update.effective_message.reply_document(
        document=document,
        caption=t("ok.backup_caption", lang, count=storage.total_entries(user_id)),
    )


async def chart_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/chart — PNG bar chart of the last 14 days with the target line."""
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    today_date = date.fromisoformat(_local_date(user))
    dates = [(today_date - timedelta(days=offset)).isoformat() for offset in range(13, -1, -1)]
    daily = storage.daily_totals(user_id, dates[0])
    payload = render_calorie_chart(daily, dates, user.get("target_kcal"), lang)
    await update.effective_message.reply_photo(
        photo=io.BytesIO(payload),
        caption=t("fmt.chart_title", lang, days=14),
    )


def _more_keyboard(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(t("btn.menu_setup", lang), callback_data="cmd:setup"),
                InlineKeyboardButton(t("btn.menu_chart", lang), callback_data="cmd:chart"),
            ],
            [
                InlineKeyboardButton(t("btn.menu_reset", lang), callback_data="cmd:reset"),
                InlineKeyboardButton(t("btn.menu_lang", lang), callback_data="cmd:lang"),
            ],
            [
                InlineKeyboardButton(t("btn.menu_backup", lang), callback_data="cmd:backup"),
                InlineKeyboardButton(t("btn.menu_export", lang), callback_data="cmd:export"),
            ],
            [
                InlineKeyboardButton(t("btn.menu_card", lang), callback_data="cmd:card"),
                InlineKeyboardButton(t("btn.close", lang), callback_data="cmd:close"),
            ],
        ]
    )


async def show_more(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«⚙️ Ещё» — inline menu of commands that need no arguments."""
    storage: Storage = context.application.bot_data["storage"]
    lang = _lang(storage.get_user(_user_id(update)))
    await update.effective_message.reply_text(
        t("ok.more_title", lang), reply_markup=_more_keyboard(lang)
    )


async def more_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Buttons of the ⚙️ menu: run a command in place or switch the language."""
    query = update.callback_query
    storage: Storage = context.application.bot_data["storage"]
    user_id = query.from_user.id
    lang = _lang(storage.get_user(user_id))
    parts = query.data.split(":")
    item = parts[1] if len(parts) > 1 else "close"
    await query.answer()
    if item == "close":
        await query.edit_message_text(t("ok.more_closed", lang))
        return
    if item == "lang":
        keyboard = InlineKeyboardMarkup(
            [
                [InlineKeyboardButton("🇷🇺 RU", callback_data="cmd:setlang:ru")],
                [InlineKeyboardButton("🇬🇧 EN", callback_data="cmd:setlang:en")],
                [InlineKeyboardButton(t("btn.close", lang), callback_data="cmd:close")],
            ]
        )
        try:
            await query.edit_message_text(t("ok.lang_format", lang), reply_markup=keyboard)
        except TelegramError:
            pass
        return
    if item == "setlang":
        value = parts[2] if len(parts) > 2 and parts[2] in {"ru", "en"} else "ru"
        storage.set_lang(user_id, value)
        try:
            await query.edit_message_text(t("ok.lang_ru" if value == "ru" else "ok.lang_en", value))
        except TelegramError:
            pass
        return
    dispatch = {
        "setup": setup_command,
        "reset": reset_command,
        "chart": chart_command,
        "backup": backup_command,
        "export": export_command,
        "card": card_command,
    }
    handler = dispatch.get(item)
    if handler:
        await handler(update, context)


# ------------------------------------------------------- repeat / export / import


async def _start_repeat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    today_iso = _local_date(user)
    yesterday = (date.fromisoformat(today_iso) - timedelta(days=1)).isoformat()
    entries = storage.entries_for_date(user_id, yesterday)
    if not entries:
        await update.effective_message.reply_text(t("error.repeat_nothing", lang))
        return
    key, pending = _new_pending(context, user_id)
    repeat_data = [(entry.name, entry.grams, (entry.kcal, entry.protein, entry.fat, entry.carbs)) for entry in entries]
    pending[(user_id, key)] = {"kind": "repeat", "repeat": repeat_data, "created_at": time.time()}
    total = round(sum(nutrients[0] for _, _, nutrients in repeat_data))
    buttons = [
        [InlineKeyboardButton(f"✅ {len(entries)} · {fmt_num(total)} kcal", callback_data=f"repeat:{key}")],
        [InlineKeyboardButton(t("btn.no", lang), callback_data=f"cancel:{key}")],
    ]
    lines = [t("ok.repeat_yesterday", lang, day=yesterday)]
    for name, grams, nutrients in repeat_data:
        lines.append(t("ok.list_item", lang, name=html.escape(name), grams=fmt_num(grams), kcal=fmt_num(nutrients[0])))
    lines.append(t("ok.repeat_ask", lang, kcal=fmt_num(total)))
    await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=InlineKeyboardMarkup(buttons))


async def repeat_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _start_repeat(update, context)


async def repeat_apply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    _, key = query.data.split(":", 1)
    user_id = query.from_user.id
    pending = context.application.bot_data.setdefault("pending", {})
    if key == "ask":
        await _start_repeat(update, context)
        return
    pending_item = pending.pop((user_id, key), None)
    if not pending_item or pending_item.get("kind") != "repeat":
        storage: Storage = context.application.bot_data["storage"]
        user = storage.get_user(user_id)
        lang = _lang(user)
        await query.edit_message_text(t("error.repeat_expired", lang))
        return
    storage: Storage = context.application.bot_data["storage"]
    user = storage.get_user(user_id)
    lang = _lang(user)
    lines = [t("ok.repeat_done", lang)]
    for name, grams, nutrients in pending_item["repeat"]:
        storage.add_entry(user_id, name, grams, nutrients)
        lines.append(t("ok.list_item", lang, name=html.escape(name), grams=fmt_num(grams), kcal=fmt_num(nutrients[0])))
    lines.append(_day_status(storage, user_id, lang, user))
    lines.append(_achievements_note(storage, user_id, lang))
    await query.edit_message_text("\n".join(lines), parse_mode="HTML")


async def repeat_last(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """🔁 button under /today: log the last used portion of a recent product."""
    query = update.callback_query
    name = query.data.split(":", 1)[1]
    storage: Storage = context.application.bot_data["storage"]
    user_id = query.from_user.id
    user = storage.get_user(user_id)
    lang = _lang(user)
    last = storage.last_entry_for_name(user_id, name)
    if last is None:
        await query.answer(t("error.forgot_food", lang, name=name))
        return
    storage.add_entry(user_id, last.name, last.grams, (last.kcal, last.protein, last.fat, last.carbs))
    await query.answer(t("ok.repeat_again", lang, grams=fmt_num(last.grams), kcal=fmt_num(last.kcal)))
    entries, _ = storage.today(user_id)
    water = storage.get_water(user_id, _local_date(user))
    streak = storage.streak_days(user_id)
    text = today_text(entries, user, water, streak, lang=lang)
    try:
        await query.edit_message_text(
            text, parse_mode="HTML", reply_markup=build_today_keyboard(storage, user_id, lang)
        )
    except TelegramError:
        pass


async def export_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    rows = storage.export_rows(user_id)
    if not rows:
        await update.effective_message.reply_text(t("error.no_export", lang))
        return
    tz_name = storage.get_user(user_id)["timezone"]
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(["Дата", "Время", "Продукт", "Граммы", "Ккал", "Белки", "Жиры", "Углеводы"])
    for local_date, name, grams, kcal, protein, fat, carbs, logged_at in rows:
        writer.writerow(
            [local_date, time_hhmm(logged_at, tz_name), name, fmt_num(grams), fmt_num(kcal), fmt_num(protein), fmt_num(fat), fmt_num(carbs)]
        )
    # UTF-8 BOM so Excel opens Cyrillic correctly.
    payload = ("﻿" + buffer.getvalue()).encode("utf-8")
    document = io.BytesIO(payload)
    document.name = f"kbju_export_{storage.local_date(user_id)}.csv"
    await update.effective_message.reply_document(
        document=document, caption=t("ok.export_done", lang, count=len(rows))
    )


def parse_import_csv(storage: Storage, user_id: int, text: str) -> tuple[int, list[str], int]:
    """Parse the bot's own export format; skips rows already in the diary (date, name, grams)."""
    rows = list(csv.reader(io.StringIO(text), delimiter=";"))
    if not rows:
        return 0, ["пустой файл"], 0
    header = [cell.strip().lower() for cell in rows[0]]
    start = 1 if header and header[0] in {"дата", "date"} else 0
    tz_name = storage.get_user(user_id)["timezone"]
    imported = 0
    skipped = 0
    errors: list[str] = []
    for line_no, row in enumerate(rows[start:], start=start + 1):
        if not row or not any(cell.strip() for cell in row):
            continue
        try:
            cells = [cell.strip() for cell in row]
            local_date = cells[0]
            date.fromisoformat(local_date)
            if len(cells) >= 8:
                time_str = cells[1] or "12:00"
                name, grams_s, kcal_s, protein_s, fat_s, carbs_s = cells[2:8]
            elif len(cells) >= 7:
                time_str = "12:00"
                name, grams_s, kcal_s, protein_s, fat_s, carbs_s = cells[1:7]
            else:
                raise ValueError("ожидается 7-8 колонок")
            if not re.fullmatch(r"\d{1,2}:\d{2}", time_str):
                raise ValueError(f"плохое время «{time_str}»")
            if not name:
                raise ValueError("пустое название продукта")
            grams = float(grams_s.replace(",", "."))
            nutrients = tuple(float(value.replace(",", ".")) for value in (kcal_s, protein_s, fat_s, carbs_s))
            if grams <= 0 or any(value < 0 for value in nutrients):
                raise ValueError("некорректные значения")
            if storage.has_entry(user_id, local_date, name, grams):
                skipped += 1
                continue
            moment = datetime.fromisoformat(f"{local_date}T{time_str}").replace(tzinfo=ZoneInfo(tz_name))
            storage.import_entry(user_id, local_date, name, grams, nutrients, moment.isoformat())
            imported += 1
        except Exception as exc:  # noqa: BLE001 - report the row, keep importing
            if len(errors) < 5:
                errors.append(f"строка {line_no}: {exc}")
    return imported, errors, skipped


async def import_csv(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    document = update.effective_message.document
    try:
        telegram_file = await context.bot.get_file(document.file_id)
        data = bytes(await telegram_file.download_as_bytearray())
    except TelegramError:
        await update.effective_message.reply_text(t("error.download_failed", lang))
        return
    text = data.decode("utf-8-sig", errors="replace")
    imported, errors, skipped = parse_import_csv(storage, user_id, text)
    lines = [t("ok.import_done", lang, imported=imported)]
    if skipped:
        lines.append(t("ok.import_skipped", lang, skipped=skipped))
    if errors:
        lines.append(t("ok.import_errors", lang, errors="\n• ".join(errors)))
    if imported:
        lines.append(t("ok.import_today", lang))
    await update.effective_message.reply_text("\n".join(lines))


# --------------------------------------------------------------- recipes


def _find_recipe(storage: Storage, user_id: int, name: str) -> dict | None:
    normalized = _normalize(name)
    if not normalized:
        return None
    recipes = storage.list_recipes(user_id)
    for recipe in recipes:
        if _normalize(recipe["name"]) == normalized:
            return recipe
    matches = [recipe for recipe in recipes if normalized in _normalize(recipe["name"])]
    return matches[0] if len(matches) == 1 else None


async def recipe_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    args = context.args
    pending = context.application.bot_data.setdefault("pending", {})
    if not args:
        await update.effective_message.reply_text(t("recipe_help", lang), parse_mode="HTML")
        return
    sub = args[0].lower()
    if sub in {"save", "создать", "добавить", "новый"}:
        name = " ".join(args[1:]).strip()
        if not name:
            await update.effective_message.reply_text(t("error.recipe_name_needed", lang))
            return
        pending[(user_id, "recipe")] = {"kind": "recipe", "stage": "items", "name": name, "created_at": time.time()}
        await update.effective_message.reply_text(
            t("recipe.composition_prompt", lang, name=html.escape(name)), parse_mode="HTML"
        )
        return
    if sub in {"cancel", "отмена"}:
        removed = pending.pop((user_id, "recipe"), None)
        await update.effective_message.reply_text(
            t("error.recipe_cancelled", lang) if removed else t("error.nothing_to_cancel", lang)
        )
        return
    if sub in {"список", "list"}:
        recipes = storage.list_recipes(user_id)
        if not recipes:
            await update.effective_message.reply_text(t("recipe.list_empty", lang))
            return
        lines = [t("recipe.list", lang)]
        for recipe in recipes:
            per_portion = recipe["total_kcal"] / recipe["portions"]
            lines.append(
                t(
                    "recipe.list_item",
                    lang,
                    name=html.escape(recipe["name"]),
                    portions=recipe["portions"],
                    kcal=fmt_num(round(per_portion)),
                )
            )
        lines.append(t("recipe.list_hint", lang))
        await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML")
        return
    if sub in {"delete", "удалить"}:
        name = " ".join(args[1:]).strip()
        recipe = _find_recipe(storage, user_id, name)
        if not recipe:
            await update.effective_message.reply_text(t("error.recipe_unknown", lang, name=html.escape(name)), parse_mode="HTML")
            return
        storage.delete_recipe(user_id, recipe["name"])
        await update.effective_message.reply_text(t("recipe.deleted", lang, name=html.escape(recipe["name"])), parse_mode="HTML")
        return

    # Consume: /recipe <name> [portions]
    tokens = list(args)
    portions_arg = None
    if len(tokens) >= 2 and tokens[-1].isdigit():
        candidate = int(tokens.pop())
        if not 1 <= candidate <= 20:
            await update.effective_message.reply_text(t("error.recipe_portions", lang))
            return
        portions_arg = candidate
    name = " ".join(tokens)
    recipe = _find_recipe(storage, user_id, name)
    if not recipe:
        await update.effective_message.reply_text(
            t("error.recipe_unknown", lang, name=html.escape(name)), parse_mode="HTML"
        )
        return
    count = portions_arg or 1
    items = storage.recipe_items(user_id, recipe["name"])
    batch_grams = sum(item["grams"] for item in items)
    factor = count / recipe["portions"]
    nutrients = tuple(
        round(recipe[key] * factor, 1) for key in ("total_kcal", "total_protein", "total_fat", "total_carbs")
    )
    grams = round(batch_grams * factor, 1)
    per_portion = recipe["total_kcal"] / recipe["portions"]
    storage.add_entry(user_id, recipe["name"], grams, nutrients)
    suffix = f" ×{count}" if count > 1 else ""
    lines = [
        t(
            "recipe.eaten",
            lang,
            name=html.escape(recipe["name"]),
            suffix=suffix,
            kcal=fmt_num(round(per_portion)),
            count=count,
            total=fmt_num(nutrients[0]),
        ),
        _day_status(storage, user_id, lang, user),
        _achievements_note(storage, user_id, lang),
    ]
    await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML")


async def _handle_recipe_items(update: Update, context: ContextTypes.DEFAULT_TYPE, raw: str) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    pending = context.application.bot_data.setdefault("pending", {})
    state = pending.get((user_id, "recipe"))
    if not state:
        return
    items = parse_food_items(raw)
    if not items:
        await update.effective_message.reply_text(t("recipe.bad_composition", lang), parse_mode="HTML")
        return
    resolved: list[tuple[str, float, float, float, float, float]] = []
    unresolved: list[str] = []
    for item in items:
        food: Food | None = None
        recalled = storage.recall_food(user_id, _normalize(item.query))
        if recalled:
            food = Food(recalled["name"], recalled["kcal"], recalled["protein"], recalled["fat"], recalled["carbs"], "Запомнено")
        else:
            scored = local_search_scored(item.query)
            if scored and scored[0][0] >= 100:
                food = scored[0][1]
        if food is None:
            unresolved.append(item.query)
            continue
        grams = resolve_grams(item, food)
        nutrients = scale_nutrients(food, grams)
        resolved.append((food.name, grams, *nutrients))
    if unresolved:
        await update.effective_message.reply_text(
            t("recipe.unresolved", lang, names=", ".join(html.escape(name) for name in unresolved)),
            parse_mode="HTML",
        )
        return
    totals = (
        round(sum(row[2] for row in resolved), 1),
        round(sum(row[3] for row in resolved), 1),
        round(sum(row[4] for row in resolved), 1),
        round(sum(row[5] for row in resolved), 1),
    )
    state.update(stage="portions", items=resolved, totals=totals)
    pending[(user_id, "recipe")] = state
    lines = [t("recipe.header", lang, name=html.escape(state["name"]), count=len(resolved))]
    for name, grams, kcal, _, _, _ in resolved:
        lines.append(t("ok.list_item", lang, name=html.escape(name), grams=fmt_num(grams), kcal=fmt_num(kcal)))
    lines.append(t("recipe.batch_total", lang, macros=macros_line(*totals, lang)))
    buttons = [
        [InlineKeyboardButton(t("recipe.portion_button", lang, n=count), callback_data=f"recipe:recipe:{count}")]
        for count in (1, 2, 3, 4)
    ]
    buttons.append([InlineKeyboardButton(t("btn.cancel", lang), callback_data="cancel:recipe")])
    await update.effective_message.reply_text(
        "\n".join(lines), parse_mode="HTML", reply_markup=InlineKeyboardMarkup(buttons)
    )


async def recipe_apply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    _, key, portions_s = query.data.split(":")
    user_id = query.from_user.id
    pending = context.application.bot_data.setdefault("pending", {})
    state = pending.pop((user_id, key), None)
    storage: Storage = context.application.bot_data["storage"]
    user = storage.get_user(user_id)
    lang = _lang(user)
    if not state or state.get("kind") != "recipe" or state.get("stage") != "portions":
        await query.edit_message_text(t("recipe.expired", lang))
        return
    portions = int(portions_s)
    storage.save_recipe(user_id, state["name"], portions, state["totals"], state["items"])
    per_portion = state["totals"][0] / portions
    await query.edit_message_text(
        t(
            "recipe.saved",
            lang,
            name=html.escape(state["name"]),
            portions=portions,
            kcal=fmt_num(round(per_portion)),
        ),
        parse_mode="HTML",
    )


# ------------------------------------------------------- achievements helpers


def _achievements_note(storage: Storage, user_id: int, lang: str = "ru") -> str:
    new = newly_unlocked(storage, user_id, lang)
    if not new:
        return ""
    return "".join(t("ok.badges_new", lang, emoji=a.emoji, title=a.title, desc=a.description) for a in new)


def _day_status(storage: Storage, user_id: int, lang: str = "ru", user: dict | None = None) -> str:
    _, totals = storage.today(user_id)
    if user is None:
        user = storage.get_user(user_id)
    target = user.get("target_kcal")
    of = f" / {fmt_num(target)}" if target else ""
    status = target_status(totals[0], target, lang) or ""
    streak = storage.streak_days(user_id)
    streak_part = f" · 🔥 {fmt_num(streak)} {plural_days(streak, lang)}" if streak else ""
    return t(
        "fmt.day_status",
        lang,
        kcal=fmt_num(totals[0]),
        of=of,
        status=status,
        streak=streak_part,
    ).rstrip()


# ------------------------------------------------------------- food logging


def _log_food(
    storage: Storage,
    user_id: int,
    food: Food,
    grams: float,
    meal: str | None = None,
    lang: str = "ru",
) -> tuple[object, tuple[float, float, float, float], str]:
    entries, _ = storage.today(user_id)
    name_norm = _normalize(food.name)
    duplicates = sum(1 for entry in entries if _normalize(entry.name) == name_norm)
    nutrients = scale_nutrients(food, grams)
    entry = storage.add_entry(user_id, food.name, grams, nutrients, meal=meal)
    note = ""
    if duplicates:
        note = t("ok.daily_note", lang, name=html.escape(food.name), count=duplicates)
    return entry, nutrients, note


def _remember(storage: Storage, user_id: int, item: FoodItem, food: Food) -> None:
    storage.remember_food(
        user_id,
        _normalize(item.query),
        {"name": food.name, "kcal": food.kcal, "protein": food.protein, "fat": food.fat, "carbs": food.carbs},
    )


def _new_pending(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> tuple[str, dict]:
    key = secrets.token_hex(3)
    pending = context.application.bot_data.setdefault("pending", {})
    now = time.time()
    for pending_key, pending_value in list(pending.items()):
        if now - pending_value.get("created_at", 0) > 3600:
            pending.pop(pending_key, None)
    return key, pending


def _rate_ok(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> bool:
    """P2: at most SEARCH_RATE_LIMIT catalog searches per user per minute."""
    now = time.time()
    hits = context.application.bot_data.setdefault("search_hits", {})
    window = [moment for moment in hits.get(user_id, []) if now - moment < SEARCH_RATE_WINDOW]
    if len(window) >= SEARCH_RATE_LIMIT:
        hits[user_id] = window
        return False
    window.append(now)
    hits[user_id] = window
    return True


async def _find_candidates(
    context: ContextTypes.DEFAULT_TYPE, query: str, user_id: int
) -> tuple[list[Food], bool, bool]:
    """Search local + Open Food Facts, falling back to the closest fuzzy match (approximate).

    Returns (foods, approximate, throttled). When throttled only the local/fuzzy path runs.
    """
    if not _rate_ok(context, user_id):
        best = fuzzy_best(query)
        if best:
            return [best], True, True
        return [], False, True
    foods = await context.application.bot_data["catalog"].search(query)
    if foods:
        return foods, False, False
    best = fuzzy_best(query)
    if best:
        return [best], True, False
    return [], False, False


async def _offer_foods(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    foods: list[Food],
    item: FoodItem,
    original: str,
    approximate: bool = False,
) -> None:
    lang = _lang(context.application.bot_data["storage"].get_user(update.effective_user.id))
    key, pending = _new_pending(context, update.effective_user.id)
    pending[(update.effective_user.id, key)] = {
        "foods": foods,
        "item": item,
        "original": original,
        "created_at": time.time(),
    }
    buttons = []
    for index, food in enumerate(foods):
        grams = resolve_grams(item, food)
        macros = scale_nutrients(food, grams)
        title = food.name[:45]
        label = f"{'≈ ' if approximate else ''}{title} · {fmt_num(macros[0])} ккал"
        buttons.append([InlineKeyboardButton(label[:60], callback_data=f"pick:{key}:{index}")])
    buttons.append([InlineKeyboardButton(t("btn.cancel", lang), callback_data=f"cancel:{key}")])
    prefix = t("ok.pick_approx", lang) if approximate else ""
    msg = t("ok.pick_food", lang, approx=prefix, query=html.escape(original[:100]))
    await update.effective_message.reply_text(msg, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(buttons))


async def _offer_portion(
    update: Update, context: ContextTypes.DEFAULT_TYPE, food: Food, item: FoodItem, original: str
) -> None:
    lang = _lang(context.application.bot_data["storage"].get_user(update.effective_user.id))
    key, pending = _new_pending(context, update.effective_user.id)
    pending[(update.effective_user.id, key)] = {
        "foods": [food],
        "item": item,
        "original": original,
        "created_at": time.time(),
    }
    buttons = [
        [InlineKeyboardButton(f"{grams} г", callback_data=f"portion:{key}:{grams}")] for grams in PORTION_CHOICES
    ]
    buttons.append([InlineKeyboardButton(t("btn.cancel", lang), callback_data=f"cancel:{key}")])
    msg = t("ok.portion_ask", lang, name=html.escape(food.name))
    await update.effective_message.reply_text(msg, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(buttons))


async def _handle_correction(update: Update, context: ContextTypes.DEFAULT_TYPE, new_grams: float) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    entries, _ = storage.today(user_id)
    if not entries:
        await update.effective_message.reply_text(t("error.nothing_correct", lang))
        return
    last = entries[-1]
    factor = new_grams / last.grams if last.grams else 1
    nutrients = tuple(round(value * factor, 1) for value in (last.kcal, last.protein, last.fat, last.carbs))
    updated = storage.update_last_entry(user_id, new_grams, nutrients)
    await update.effective_message.reply_text(
        t(
            "ok.correction",
            lang,
            name=html.escape(updated.name),
            new=fmt_num(new_grams),
            old=fmt_num(last.grams),
            macros=macros_line(*nutrients, lang),
            status=_day_status(storage, user_id, lang, user),
        ),
        parse_mode="HTML",
    )


def _meal_label(entry, lang: str) -> str:
    return f"{MEAL_EMOJI.get(entry.meal, '')} {meal_title(entry.meal, lang)}"


async def _handle_single_item(
    update: Update, context: ContextTypes.DEFAULT_TYPE, item: FoodItem, original: str
) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    recalled = storage.recall_food(user_id, _normalize(item.query))
    if recalled:
        food = Food(recalled["name"], recalled["kcal"], recalled["protein"], recalled["fat"], recalled["carbs"], "Запомнено")
        grams = resolve_grams(item, food)
        entry, nutrients, note = _log_food(storage, user_id, food, grams, meal=item.meal, lang=lang)
        await update.effective_message.reply_text(
            t(
                "ok.log_remembered",
                lang,
                name=html.escape(entry.name),
                grams=fmt_num(grams),
                meal=_meal_label(entry, lang),
                macros=macros_line(*nutrients, lang),
                note=note,
                status=_day_status(storage, user_id, lang, user),
                badges=_achievements_note(storage, user_id, lang),
            ),
            parse_mode="HTML",
            reply_markup=_undo_keyboard(lang),
        )
        return
    foods, approximate, throttled = await _find_candidates(context, item.query, user_id)
    if not foods:
        key = "error.rate_limit" if throttled else "error.food_not_found"
        await update.effective_message.reply_text(t(key, lang))
        return
    if len(foods) == 1 and is_mixed_dish(item.query) and not item.explicit_amount:
        await _offer_portion(update, context, foods[0], item, original)
        return
    await _offer_foods(update, context, foods, item, original, approximate=approximate)


async def _handle_multiple_items(
    update: Update, context: ContextTypes.DEFAULT_TYPE, items: list[FoodItem], original: str
) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    logged_lines: list[str] = []
    logged_ids: list[int] = []
    ambiguous: list[FoodItem] = []
    for item in items:
        food: Food | None = None
        recalled = storage.recall_food(user_id, _normalize(item.query))
        if recalled:
            food = Food(recalled["name"], recalled["kcal"], recalled["protein"], recalled["fat"], recalled["carbs"], "Запомнено")
        else:
            scored = local_search_scored(item.query)
            if scored and scored[0][0] >= 100:
                food = scored[0][1]
        if food is None:
            ambiguous.append(item)
            continue
        if is_mixed_dish(item.query) and not item.explicit_amount:
            await _offer_portion(update, context, food, item, original)
            continue
        grams = resolve_grams(item, food)
        entry, nutrients, note = _log_food(storage, user_id, food, grams, meal=item.meal, lang=lang)
        logged_ids.append(entry.id)
        logged_lines.append(
            t(
                "ok.list_item",
                lang,
                name=html.escape(entry.name),
                grams=fmt_num(grams),
                kcal=fmt_num(nutrients[0]),
            )
            + note
        )
    if logged_lines:
        lines = [t("ok.log_list", lang)]
        lines.extend(logged_lines)
        lines.append(_day_status(storage, user_id, lang, user))
        lines.append(_achievements_note(storage, user_id, lang))
        await update.effective_message.reply_text(
            "\n".join(lines),
            parse_mode="HTML",
            reply_markup=_batch_undo_keyboard(context, user_id, logged_ids, lang),
        )
    for item in ambiguous:
        foods, approximate, throttled = await _find_candidates(context, item.query, user_id)
        if not foods:
            key = "error.rate_limit" if throttled else "error.food_not_found_short"
            await update.effective_message.reply_text(t(key, lang, query=html.escape(item.query)), parse_mode="HTML")
            continue
        await _offer_foods(update, context, foods, item, original, approximate=approximate)


# ----------------------------------------------------------- setup wizard (P0)


def calculate_target(
    sex: str, age: int, height: float, weight: float, activity: str, goal: str
) -> dict[str, float]:
    """Mifflin-St Jeor BMR → TDEE → goal-adjusted kcal + macro targets."""
    male = (sex or "m").lower().startswith("m")
    bmr = 10 * weight + 6.25 * height - 5 * age + (5 if male else -161)
    kcal = round(bmr * SETUP_ACTIVITY.get(activity, 1.2) * SETUP_GOAL.get(goal, 1.0) / 10) * 10
    protein = round(weight * (1.8 if goal == "cut" else 1.6))
    fat = round(kcal * 0.25 / 9)
    carbs = max(0, round((kcal - 4 * protein - 9 * fat) / 4))
    return {"bmr": round(bmr), "kcal": kcal, "protein": protein, "fat": fat, "carbs": carbs}


def _setup_state(bot_data: dict, user_id: int, create: bool = False) -> dict | None:
    setup = bot_data.setdefault("setup", {})
    state = setup.get(user_id)
    if state and time.time() - state.get("created_at", 0) > SETUP_TTL_SECONDS:
        setup.pop(user_id, None)
        state = None
    if state is None and create:
        state = {"step": "sex", "created_at": time.time()}
        setup[user_id] = state
    return state


def _sex_keyboard(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(t("setup.male", lang), callback_data="setup:sex:m"),
                InlineKeyboardButton(t("setup.female", lang), callback_data="setup:sex:f"),
            ]
        ]
    )


def _activity_keyboard(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(t(f"setup.act.{key}", lang), callback_data=f"setup:act:{key}")
                for key in ("sedentary", "light")
            ],
            [
                InlineKeyboardButton(t(f"setup.act.{key}", lang), callback_data=f"setup:act:{key}")
                for key in ("moderate", "high")
            ],
        ]
    )


def _goal_keyboard(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(t(f"setup.goal.{key}", lang), callback_data=f"setup:goal:{key}")
                for key in ("cut", "keep", "gain")
            ]
        ]
    )


def _confirm_keyboard(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(t("btn.apply", lang), callback_data="setup:apply")],
            [InlineKeyboardButton(t("btn.no", lang), callback_data="setup:cancel")],
        ]
    )


async def setup_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/setup — onboarding wizard: sex, age, height, weight, activity, goal."""
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    _setup_state(context.application.bot_data, user_id, create=True)
    await update.effective_message.reply_text(
        t("setup.start", lang), parse_mode="HTML", reply_markup=_sex_keyboard(lang)
    )


async def setup_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    storage: Storage = context.application.bot_data["storage"]
    user_id = query.from_user.id
    user = storage.get_user(user_id)
    lang = _lang(user)
    parts = query.data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    value = parts[2] if len(parts) > 2 else ""
    state = _setup_state(context.application.bot_data, user_id)
    if state is None:
        await query.answer(t("setup.expired", lang))
        return
    if action == "sex" and value in {"m", "f"} and state.get("step") == "sex":
        state["sex"] = value
        state["step"] = "age"
        await query.answer()
        await query.edit_message_text(t("setup.ask_age", lang))
        return
    if action == "act" and value in SETUP_ACTIVITY and state.get("step") == "activity":
        state["activity"] = value
        state["step"] = "goal"
        await query.answer()
        await query.edit_message_text(
            t("setup.goal", lang), parse_mode="HTML", reply_markup=_goal_keyboard(lang)
        )
        return
    if action == "goal" and value in SETUP_GOAL and state.get("step") == "goal":
        state["goal"] = value
        result = calculate_target(
            state.get("sex", "m"),
            state.get("age", 30),
            state.get("height", 170),
            state.get("weight", 70),
            state.get("activity", "sedentary"),
            value,
        )
        state.update(step="confirm", result=result)
        await query.answer()
        await query.edit_message_text(
            t(
                "setup.summary",
                lang,
                bmr=fmt_num(result["bmr"]),
                kcal=fmt_num(result["kcal"]),
                protein=fmt_num(result["protein"]),
                fat=fmt_num(result["fat"]),
                carbs=fmt_num(result["carbs"]),
            ),
            parse_mode="HTML",
            reply_markup=_confirm_keyboard(lang),
        )
        return
    if action == "apply":
        if state.get("step") != "confirm" or "result" not in state:
            await query.answer(t("error.invalid_choice", lang))
            return
        result = state["result"]
        storage.set_targets(
            user_id, result["kcal"], result["protein"], result["fat"], result["carbs"]
        )
        storage.set_profile(user_id, state.get("sex", "m"), state.get("age", 30), state.get("height", 170))
        if storage.latest_weight(user_id) is None and state.get("weight"):
            storage.set_weight(user_id, state["weight"])
        context.application.bot_data["setup"].pop(user_id, None)
        await query.answer()
        await query.edit_message_text(t("setup.applied", lang, kcal=fmt_num(result["kcal"])))
        return
    if action == "cancel":
        context.application.bot_data.setdefault("setup", {}).pop(user_id, None)
        await query.answer()
        await query.edit_message_text(t("setup.cancelled", lang))
        return
    await query.answer(t("error.invalid_choice", lang))


async def _handle_setup_text(update: Update, context: ContextTypes.DEFAULT_TYPE, state: dict, raw: str) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    step = state.get("step")
    value_raw = raw.strip().replace(",", ".")
    if step == "age":
        try:
            age = int(value_raw)
            if not SETUP_AGE_RANGE[0] <= age <= SETUP_AGE_RANGE[1]:
                raise ValueError
        except ValueError:
            await update.effective_message.reply_text(t("error.setup_bad_age", lang))
            return
        state["age"] = age
        state["step"] = "height"
        await update.effective_message.reply_text(t("setup.ask_height", lang))
        return
    if step == "height":
        try:
            height = float(value_raw)
            if not SETUP_HEIGHT_RANGE[0] <= height <= SETUP_HEIGHT_RANGE[1]:
                raise ValueError
        except ValueError:
            await update.effective_message.reply_text(t("error.setup_bad_height", lang))
            return
        state["height"] = height
        state["step"] = "weight"
        await update.effective_message.reply_text(t("setup.ask_weight", lang))
        return
    if step == "weight":
        try:
            weight = float(value_raw)
            if not SETUP_WEIGHT_RANGE[0] <= weight <= SETUP_WEIGHT_RANGE[1]:
                raise ValueError
        except ValueError:
            await update.effective_message.reply_text(t("error.setup_bad_weight", lang))
            return
        state["weight"] = weight
        state["step"] = "activity"
        await update.effective_message.reply_text(
            t("setup.activity", lang), parse_mode="HTML", reply_markup=_activity_keyboard(lang)
        )
        return


# ------------------------------------------------------- /day and /add (P1)


def _parse_day_arg(raw: str, today: date) -> date | None:
    """Accept 2026-12-18, 18.12, «сегодня»/today, «вчера»/yesterday."""
    value = raw.strip().lower()
    if value in {"сегодня", "today"}:
        return today
    if value in {"вчера", "yesterday"}:
        return today - timedelta(days=1)
    for pattern in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m"):
        try:
            parsed = datetime.strptime(value, pattern).date()
            if pattern == "%d.%m":
                parsed = parsed.replace(year=today.year)
            return parsed
        except ValueError:
            continue
    return None


def _day_view(
    storage: Storage, user_id: int, user: dict, target: date, lang: str
) -> tuple[str, InlineKeyboardMarkup]:
    today_date = date.fromisoformat(_local_date(user))
    day_iso = target.isoformat()
    entries = storage.entries_for_date(user_id, day_iso)
    water = storage.get_water(user_id, day_iso)
    heading = t("fmt.day", lang, day=day_iso, tz=user["timezone"])
    text = today_text(
        entries, user, water, streak=0, heading=heading, lang=lang, past_day=target != today_date
    )
    rows = [[InlineKeyboardButton("◀️", callback_data=f"day:{(target - timedelta(days=1)).isoformat()}")]]
    if target < today_date:
        rows[0].append(
            InlineKeyboardButton("▶️", callback_data=f"day:{(target + timedelta(days=1)).isoformat()}")
        )
    if target != today_date:
        rows.append([InlineKeyboardButton(t("btn.day_today", lang), callback_data="day:today")])
    return text, InlineKeyboardMarkup(rows)


async def day_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/day [date] — view a past day with ◀️/▶️ navigation."""
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    today_date = date.fromisoformat(_local_date(user))
    if context.args:
        target = _parse_day_arg(context.args[0], today_date)
        if target is None:
            await update.effective_message.reply_text(t("error.date_format", lang))
            return
    else:
        target = today_date - timedelta(days=1)
    if target > today_date:
        await update.effective_message.reply_text(t("error.future_date", lang))
        return
    text, keyboard = _day_view(storage, user_id, user, target, lang)
    await update.effective_message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)


async def day_view_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    storage: Storage = context.application.bot_data["storage"]
    user_id = query.from_user.id
    user = storage.get_user(user_id)
    lang = _lang(user)
    today_date = date.fromisoformat(_local_date(user))
    raw = query.data.split(":", 1)[1] if ":" in query.data else "today"
    if raw == "today":
        target = today_date
    else:
        try:
            target = date.fromisoformat(raw)
        except ValueError:
            await query.edit_message_text(t("error.date_format", lang))
            return
    if target > today_date:
        await query.edit_message_text(t("error.future_date", lang))
        return
    text, keyboard = _day_view(storage, user_id, user, target, lang)
    try:
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)
    except TelegramError:
        pass


async def add_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/add <date> <product…> — log food for a past day (local/remembered foods only)."""
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    user = storage.get_user(user_id)
    lang = _lang(user)
    if len(context.args) < 2:
        await update.effective_message.reply_text(t("error.backdate_usage", lang))
        return
    today_date = date.fromisoformat(_local_date(user))
    target = _parse_day_arg(context.args[0], today_date)
    if target is None:
        await update.effective_message.reply_text(t("error.date_format", lang))
        return
    if target > today_date:
        await update.effective_message.reply_text(t("error.future_date", lang))
        return
    rest = " ".join(context.args[1:])
    items = parse_food_items(rest)
    if not items:
        await update.effective_message.reply_text(t("error.backdate_usage", lang))
        return
    resolved: list[tuple[FoodItem, Food]] = []
    missing: list[str] = []
    for item in items:
        food: Food | None = None
        recalled = storage.recall_food(user_id, _normalize(item.query))
        if recalled:
            food = Food(recalled["name"], recalled["kcal"], recalled["protein"], recalled["fat"], recalled["carbs"], "Запомнено")
        else:
            scored = local_search_scored(item.query)
            if scored and scored[0][0] >= 100:
                food = scored[0][1]
        if food is None:
            missing.append(item.query)
        else:
            resolved.append((item, food))
    if missing:
        await update.effective_message.reply_text(
            t("error.backdate_unknown", lang, names=", ".join(html.escape(name) for name in missing)),
            parse_mode="HTML",
        )
        return
    day_iso = target.isoformat()
    lines = []
    for item, food in resolved:
        grams = resolve_grams(item, food)
        nutrients = scale_nutrients(food, grams)
        storage.add_entry(user_id, food.name, grams, nutrients, meal=item.meal, local_date=day_iso)
        lines.append(
            t(
                "ok.list_item",
                lang,
                name=html.escape(food.name),
                grams=fmt_num(grams),
                kcal=fmt_num(nutrients[0]),
            )
        )
    entries = storage.entries_for_date(user_id, day_iso)
    day_kcal = round(sum(entry.kcal for entry in entries), 1)
    target_kcal = user.get("target_kcal")
    status = target_status(day_kcal, target_kcal, lang) or ""
    status_line = t(
        "fmt.day_status",
        lang,
        kcal=fmt_num(day_kcal),
        of=f" / {fmt_num(target_kcal)}" if target_kcal else "",
        status=status,
        streak="",
    ).rstrip()
    await update.effective_message.reply_text(
        t("ok.backdated", lang, day=day_iso, lines="\n".join(lines), status=status_line),
        parse_mode="HTML",
    )


# ------------------------------------------------------------- food logging


async def find_food(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    raw = (message.text or "").strip()
    user_id = _user_id(update)
    storage: Storage = context.application.bot_data["storage"]
    user = storage.get_user(user_id)
    lang = _lang(user)

    setup_state = _setup_state(context.application.bot_data, user_id)
    if setup_state and setup_state.get("step") in {"age", "height", "weight"}:
        await _handle_setup_text(update, context, setup_state, raw)
        return

    if not raw:
        await message.reply_text(t("error.empty_text", lang))
        return

    # Quick keyboard actions are matched first so buttons (📊 💧 🔥 ✏️ ❓ 🗑)
    # always answer instantly and never fall into food parsing or the catalog.
    normalized = _normalize(raw)
    quick_action = QUICK_TEXT_ACTIONS.get(normalized)
    if quick_action == "today":
        await show_today(update, context)
        return
    if quick_action == "water":
        await _water_add(update, context, 1)
        return
    if quick_action == "stats":
        await stats_command(update, context)
        return
    if quick_action == "repeat":
        await _start_repeat(update, context)
        return
    if quick_action == "help":
        await help_command(update, context)
        return
    if quick_action == "more":
        await show_more(update, context)
        return
    if quick_action == "chart":
        await chart_command(update, context)
        return
    if quick_action == "reset":
        await reset_command(update, context)
        return

    if raw.isdigit() and 8 <= len(raw) <= 14:
        if not _rate_ok(context, user_id):
            await message.reply_text(t("error.rate_limit", lang))
            return
        food = await context.application.bot_data["catalog"].barcode(raw)
        if not food:
            await message.reply_text(t("error.barcode_not_found", lang))
            return
        item = FoodItem(query=f"штрихкод {raw}", grams=100.0, explicit_amount=True, raw=raw)
        await _offer_foods(update, context, [food], item, f"штрихкод {raw}")
        return

    corrected = parse_correction(raw)
    if corrected is not None:
        await _handle_correction(update, context, corrected)
        return

    if normalized in {"мой обычный завтрак", "мой завтрак", "обычный завтрак"} or normalized.startswith(
        "мой обычный завтрак "
    ):
        await _log_breakfast(update, context)
        return
    if "завтрак" in normalized and ("запомни" in normalized or "сохрани" in normalized):
        await _save_breakfast(update, context)
        return
    if "частые продукты" in normalized or normalized in {"что я чаще всего ем", "часто ем", "мои частые"}:
        await frequent_command(update, context)
        return

    # Recipe composition takes over normal food parsing while a recipe is being created.
    recipe_state = context.application.bot_data.setdefault("pending", {}).get((user_id, "recipe"))
    if recipe_state and recipe_state.get("stage") == "items":
        await _handle_recipe_items(update, context, raw)
        return

    items = parse_food_items(raw)
    if not items:
        await message.reply_text(t("error.empty_text", lang))
        return
    if len(items) == 1:
        await _handle_single_item(update, context, items[0], raw)
    else:
        await _handle_multiple_items(update, context, items, raw)


async def choose_food(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    action, key, *parts = query.data.split(":")
    user_id = query.from_user.id
    pending = context.application.bot_data.setdefault("pending", {})
    storage: Storage = context.application.bot_data["storage"]
    user = storage.get_user(user_id)
    lang = _lang(user)
    if action == "cancel":
        cancelled = pending.pop((user_id, key), None)
        if cancelled and cancelled.get("kind") == "repeat":
            await query.edit_message_text(t("error.repeat_cancelled", lang))
        elif cancelled and cancelled.get("kind") == "recipe":
            await query.edit_message_text(t("error.recipe_cancelled", lang))
        else:
            await query.edit_message_text(t("error.cancelled", lang))
        return
    pending_item = pending.get((user_id, key))
    if not pending_item:
        await query.edit_message_text(t("error.pick_expired", lang))
        return
    foods: list[Food] = pending_item["foods"]
    item: FoodItem = pending_item["item"]
    if action == "portion":
        grams = float(parts[0])
        food = foods[0]
        entry, nutrients, note = _log_food(storage, user_id, food, grams, meal=item.meal, lang=lang)
        _remember(storage, user_id, item, food)
        pending.pop((user_id, key), None)
        await query.edit_message_text(
            t(
                "ok.log",
                lang,
                name=html.escape(entry.name),
                grams=fmt_num(grams),
                meal=_meal_label(entry, lang),
                macros=macros_line(*nutrients, lang),
                note=note,
                status=_day_status(storage, user_id, lang, user),
                badges=_achievements_note(storage, user_id, lang),
            ),
            parse_mode="HTML",
            reply_markup=_undo_keyboard(lang),
        )
        return
    index = int(parts[0])
    if index < 0 or index >= len(foods):
        await query.edit_message_text(t("error.pick_failed", lang))
        return
    food = foods[index]
    if is_mixed_dish(item.query) and not item.explicit_amount:
        pending.pop((user_id, key), None)
        await _offer_portion(update, context, food, item, pending_item.get("original", item.query))
        return
    grams = resolve_grams(item, food)
    entry, nutrients, note = _log_food(storage, user_id, food, grams, meal=item.meal, lang=lang)
    _remember(storage, user_id, item, food)
    pending.pop((user_id, key), None)
    await query.edit_message_text(
        t(
            "ok.log",
            lang,
            name=html.escape(entry.name),
            grams=fmt_num(grams),
            meal=_meal_label(entry, lang),
            macros=macros_line(*nutrients, lang),
            note=note,
            status=_day_status(storage, user_id, lang, user),
            badges=_achievements_note(storage, user_id, lang),
        ),
        parse_mode="HTML",
        reply_markup=_undo_keyboard(lang),
    )


# ------------------------------------------------------------- inline mode


async def inline_search(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """@bot продукт 100 — быстрый ответ в любом чате (дневник не трогаем)."""
    inline_query = update.inline_query
    storage: Storage = context.application.bot_data["storage"]
    user_id = inline_query.from_user.id
    user = storage.get_user(user_id)
    lang = _lang(user)
    raw = (inline_query.query or "").strip()
    results: list[InlineQueryResultArticle] = []
    if raw:
        items = parse_food_items(raw)
        if items:
            item = items[0]
            recalled = storage.recall_food(user_id, _normalize(item.query))
            if recalled:
                foods = [
                    Food(recalled["name"], recalled["kcal"], recalled["protein"], recalled["fat"], recalled["carbs"], "Запомнено")
                ]
            else:
                foods = local_search(item.query)[:3]
            for food in foods:
                grams = resolve_grams(item, food)
                macros = scale_nutrients(food, grams)
                text = (
                    f"<b>{html.escape(food.name)}</b> — {fmt_num(grams)} г\n"
                    f"{macros_line(*macros, lang)}\n"
                    f"{t('inline.hint', lang, raw=html.escape(raw))}"
                )
                results.append(
                    InlineQueryResultArticle(
                        id=hashlib.sha256(f"{user_id}:{food.name}:{grams}".encode()).hexdigest()[:24],
                        title=food.name[:45],
                        description=f"{fmt_num(macros[0])} ккал · {fmt_num(grams)} г",
                        input_message_content=InputTextMessageContent(message_text=text, parse_mode="HTML"),
                    )
                )
    if not results:
        results.append(
            InlineQueryResultArticle(
                id="help",
                title=t("inline.help_title", lang),
                description=t("inline.help_desc", lang),
                input_message_content=InputTextMessageContent(message_text=t("inline.help_body", lang)),
            )
        )
    await inline_query.answer(results, cache_time=30, is_personal=True)


# ----------------------------------------------------------------- barcode


def _decode_barcode(image_bytes: bytes) -> str | None:
    try:
        import zxingcpp

        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        results = zxingcpp.read_barcodes(image)
        for result in results:
            text = result.text.strip()
            if text.isdigit() and 8 <= len(text) <= 14:
                return text
    except Exception as exc:  # optional native decoder / malformed image
        logger.info("Barcode decoding failed: %s", exc)
    return None


async def photo_barcode(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = update.effective_user.id
    user = storage.get_user(user_id)
    lang = _lang(user)
    photos = update.effective_message.photo
    photo = await context.bot.get_file(photos[-1].file_id)
    image_bytes = bytes(await photo.download_as_bytearray())
    code = await asyncio.to_thread(_decode_barcode, image_bytes)
    if not code:
        await update.effective_message.reply_text(t("error.barcode_unreadable", lang))
        return
    if not _rate_ok(context, user_id):
        await update.effective_message.reply_text(t("error.rate_limit", lang))
        return
    food = await context.application.bot_data["catalog"].barcode(code)
    if not food:
        await update.effective_message.reply_text(t("error.barcode_read_no_product", lang, code=code))
        return
    item = FoodItem(query=f"штрихкод {code}", grams=100.0, explicit_amount=True, raw=code)
    await _offer_foods(update, context, [food], item, f"штрихкод {code}")

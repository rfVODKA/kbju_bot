from __future__ import annotations

import asyncio
import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from telegram import Update
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    InlineQueryHandler,
    MessageHandler,
    filters,
)

from .formatting import fmt_num
from .handlers import (
    _build_stats_text,
    add_command,
    backup_command,
    breakfast_command,
    card_command,
    chart_command,
    choose_food,
    day_command,
    day_view_callback,
    delete_command,
    edit_command,
    export_command,
    find_food,
    frequent_command,
    goalweight_command,
    help_command,
    import_csv,
    inline_search,
    kcal_command,
    lang_command,
    more_menu,
    move_command,
    myfood_command,
    photo_barcode,
    quick_water,
    recipe_apply,
    recipe_command,
    reminder,
    repeat_apply,
    repeat_command,
    repeat_last,
    report_command,
    reset_command,
    reset_confirm,
    set_target,
    set_timezone,
    setup_callback,
    setup_command,
    show_today,
    start,
    stats_command,
    stats_view,
    trend_command,
    undo,
    undo_batch,
    undo_last,
    water_command,
    waterlimit_command,
    waterreminder_command,
    weight_command,
)
from .i18n import lang_of, t
from .nutrition import FoodCatalog
from .storage import Storage

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("kbju_bot")

REMINDER_POLL_SECONDS = 30


async def reminder_tick(application: Application, now: datetime | None = None) -> None:
    """One background pass: evening check-ins, water reminders, auto-backup, weekly report.

    Split out of reminder_loop so tests can drive it with a fixed `now`.
    """
    storage: Storage = application.bot_data["storage"]
    now = now or datetime.now(UTC)

    # Evening check-in: personalized progress when a calorie target is set.
    for user in storage.users_due_for_reminder(now):
        lang = lang_of(user)
        local_now = now.astimezone(ZoneInfo(user["timezone"]))
        day = local_now.date().isoformat()
        target = user.get("target_kcal")
        if target:
            day_totals = storage.daily_totals(user["user_id"], day)
            eaten = round(day_totals.get(day, (0.0, 0))[0])
            if eaten > target:
                status = t("fmt.over", lang, n=fmt_num(eaten - target))
            else:
                status = t("fmt.remaining", lang, n=fmt_num(target - eaten))
            text = t(
                "fmt.reminders_evening_progress",
                lang,
                kcal=fmt_num(eaten),
                target=fmt_num(target),
                status=status,
            )
        else:
            text = t("fmt.reminders_evening", lang)
        try:
            await application.bot.send_message(
                chat_id=user["user_id"],
                text=text,
            )
        except TelegramError as exc:
            logger.info("Could not send reminder to %s: %s", user["user_id"], exc)
        finally:
            storage.mark_reminder_sent(user["user_id"], day)

    # Water reminders: up to two slots a day, each marked with its own stamp.
    for user in storage.users_due_for_water_reminder(now):
        lang = lang_of(user)
        local_now = now.astimezone(ZoneInfo(user["timezone"]))
        stamp = f"{local_now.date().isoformat()} {local_now.strftime('%H:%M')}"
        try:
            await application.bot.send_message(
                chat_id=user["user_id"],
                text=t("fmt.reminders_water", lang),
            )
        except TelegramError as exc:
            logger.info("Could not send reminder to %s: %s", user["user_id"], exc)
        finally:
            storage.mark_water_reminder_sent(user["user_id"], stamp)

    # Auto-backup: Sundays 21:00–22:00 local, one JSON per ISO week (/backup auto on).
    for user in storage.users_due_for_backup(now):
        lang = lang_of(user)
        try:
            payload = storage.dump_json(user["user_id"]).encode("utf-8")
            await application.bot.send_document(
                chat_id=user["user_id"],
                document=payload,
                filename=f"kbju_backup_{user['week_key']}.json",
            )
        except TelegramError as exc:
            logger.info("Could not send auto-backup to %s: %s", user["user_id"], exc)
        finally:
            storage.mark_auto_backup_sent(user["user_id"], user["week_key"])

    # Weekly report: Sunday evening, once per ISO week, opt-out via /report off.
    for candidate in storage.weekly_report_candidates(now):
        lang = lang_of(candidate)
        try:
            report = _build_stats_text(storage, candidate["user_id"], days=7, lang=lang)
            await application.bot.send_message(
                chat_id=candidate["user_id"],
                text=t("fmt.reminders_weekly", lang, report=report),
                parse_mode="HTML",
            )
        except TelegramError as exc:
            logger.info("Could not send weekly report to %s: %s", candidate["user_id"], exc)
        finally:
            storage.mark_weekly_report_sent(candidate["user_id"], candidate["week_key"])


async def reminder_loop(application: Application) -> None:
    while True:
        await reminder_tick(application)
        await asyncio.sleep(REMINDER_POLL_SECONDS)


async def post_init(application: Application) -> None:
    load_dotenv()
    database_path = os.getenv("DATABASE_PATH", "data/bot.sqlite3")
    Path(database_path).parent.mkdir(parents=True, exist_ok=True)
    application.bot_data["storage"] = Storage(database_path, os.getenv("DEFAULT_TIMEZONE", "Asia/Novosibirsk"))
    application.bot_data["catalog"] = FoodCatalog(
        os.getenv("OFF_USER_AGENT", "KBJU Telegram Bot/1.0"),
        cache_path=Path(database_path).parent / "off_cache.json",
    )
    application.bot_data["pending"] = {}
    application.bot_data["setup"] = {}
    application.bot_data["search_hits"] = {}
    application.bot_data["reminder_task"] = asyncio.create_task(reminder_loop(application))


async def post_shutdown(application: Application) -> None:
    task = application.bot_data.get("reminder_task")
    if task:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    catalog = application.bot_data.get("catalog")
    if catalog:
        await catalog.close()


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Unhandled error while processing Telegram update: %s", context.error)
    if isinstance(update, Update) and update.effective_message:
        await update.effective_message.reply_text("Что-то пошло не так. Попробуй ещё раз чуть позже.")


def resolve_webhook(webhook_url: str, port_env: str | None = None) -> tuple[int, str, str] | None:
    """Parse `TELEGRAM_WEBHOOK_URL` → (listen_port, url_path, full_url).

    Returns None for an empty value (long polling). The URL must be http(s),
    e.g. `https://bot.example.com:8443/hooks/secret`; without an explicit port
    the bot listens on 8443 (put a TLS-terminating proxy in front of it).
    """
    url = webhook_url.strip().rstrip("/")
    if not url:
        return None
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Некорректный TELEGRAM_WEBHOOK_URL: {webhook_url}")
    port = int(port_env) if port_env else (parsed.port or 8443)
    return port, parsed.path.lstrip("/"), url


def main() -> None:
    load_dotenv()
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token or token == "put-your-token-here":
        raise SystemExit("Укажи TELEGRAM_BOT_TOKEN в .env или переменной окружения.")
    application = (
        Application.builder()
        .token(token)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("today", show_today))
    application.add_handler(CommandHandler("undo", undo))
    application.add_handler(CommandHandler("delete", delete_command))
    application.add_handler(CommandHandler("target", set_target))
    application.add_handler(CommandHandler("reminder", reminder))
    application.add_handler(CommandHandler("waterreminder", waterreminder_command))
    application.add_handler(CommandHandler("timezone", set_timezone))
    application.add_handler(CommandHandler("breakfast", breakfast_command))
    application.add_handler(CommandHandler("frequent", frequent_command))
    application.add_handler(CommandHandler("stats", stats_command))
    application.add_handler(CommandHandler("water", water_command))
    application.add_handler(CommandHandler("waterlimit", waterlimit_command))
    application.add_handler(CommandHandler("weight", weight_command))
    application.add_handler(CommandHandler("card", card_command))
    application.add_handler(CommandHandler("repeat", repeat_command))
    application.add_handler(CommandHandler("export", export_command))
    application.add_handler(CommandHandler("backup", backup_command))
    application.add_handler(CommandHandler("report", report_command))
    application.add_handler(CommandHandler("recipe", recipe_command))
    application.add_handler(CommandHandler("edit", edit_command))
    application.add_handler(CommandHandler("setup", setup_command))
    application.add_handler(CommandHandler("day", day_command))
    application.add_handler(CommandHandler("add", add_command))
    application.add_handler(CommandHandler("lang", lang_command))
    application.add_handler(CommandHandler("reset", reset_command))
    application.add_handler(CommandHandler("chart", chart_command))
    application.add_handler(CommandHandler("myfood", myfood_command))
    application.add_handler(CommandHandler("kcal", kcal_command))
    application.add_handler(CommandHandler("trend", trend_command))
    application.add_handler(CommandHandler("move", move_command))
    application.add_handler(CommandHandler("goalweight", goalweight_command))
    application.add_handler(CallbackQueryHandler(reset_confirm, pattern=r"^reset:"))
    application.add_handler(CallbackQueryHandler(undo_last, pattern=r"^undo:"))
    application.add_handler(CallbackQueryHandler(undo_batch, pattern=r"^undob:"))
    application.add_handler(CallbackQueryHandler(more_menu, pattern=r"^cmd:"))
    application.add_handler(CallbackQueryHandler(setup_callback, pattern=r"^setup:"))
    application.add_handler(CallbackQueryHandler(day_view_callback, pattern=r"^day:"))
    application.add_handler(CallbackQueryHandler(stats_view, pattern=r"^stats:"))
    application.add_handler(CallbackQueryHandler(choose_food, pattern=r"^(pick|cancel|portion):"))
    application.add_handler(CallbackQueryHandler(repeat_apply, pattern=r"^repeat:"))
    application.add_handler(CallbackQueryHandler(recipe_apply, pattern=r"^recipe:"))
    application.add_handler(CallbackQueryHandler(repeat_last, pattern=r"^again:"))
    application.add_handler(CallbackQueryHandler(quick_water, pattern=r"^water:"))
    application.add_handler(InlineQueryHandler(inline_search))
    application.add_handler(MessageHandler(filters.PHOTO, photo_barcode))
    application.add_handler(MessageHandler(filters.Document.FileExtension("csv"), import_csv))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, find_food))
    application.add_error_handler(on_error)
    webhook = resolve_webhook(
        os.getenv("TELEGRAM_WEBHOOK_URL", ""),
        os.getenv("TELEGRAM_WEBHOOK_PORT"),
    )
    if webhook:
        # Webhook mode for Docker/VPS behind a TLS proxy; empty URL → long polling.
        port, url_path, full_url = webhook
        application.run_webhook(
            listen="0.0.0.0",
            port=port,
            url_path=url_path or None,
            webhook_url=full_url,
            allowed_updates=Update.ALL_TYPES,
        )
    else:
        application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()

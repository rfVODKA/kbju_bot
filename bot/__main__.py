from __future__ import annotations

import asyncio
import html
import io
import logging
import os
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv
from PIL import Image
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

from .nutrition import Food, FoodCatalog, parse_food_request, scale_nutrients
from .storage import Storage

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("kbju_bot")

WELCOME = (
    "Привет! Я помогу найти продукт, записать его и посчитать КБЖУ за день.\n\n"
    "Напиши название и вес, например: <b>гречка варёная 180 г</b>. Если вес не указан, предложу 100 г.\n"
    "Можно отправить штрихкод цифрами или фотографию штрихкода.\n\n"
    "Команды: /today — итог дня, /undo — удалить последнюю запись, /target — цель, "
    "/reminder — вечернее напоминание, /timezone — часовой пояс, /help — справка."
)
HELP = (
    "Как пользоваться:\n"
    "• Отправь описание продукта и вес: <b>банан 120 г</b>.\n"
    "• Выбери подходящий вариант — он попадёт в дневник.\n"
    "• Для штрихкода отправь его цифрами или фото, где код хорошо виден.\n\n"
    "/today — калории и БЖУ за сегодня\n"
    "/undo — удалить последнюю запись за сегодня\n"
    "/cancel — отменить ожидание веса после сканирования штрихкода\n"
    "/target 2000 120 70 220 — цель: ккал, белки, жиры, углеводы\n"
    "/reminder 21:00 — ежедневное напоминание; /reminder off — выключить\n"
    "/timezone Asia/Novosibirsk — часовой пояс\n\n"
    "Число в конце без единицы считается граммами: «гречка 80». Для просто «гречки» покажу сухую и варёную.\n"
    "Данные приблизительные и не заменяют этикетку продукта или медицинскую рекомендацию."
)


def _user_id(update: Update) -> int:
    return update.effective_user.id


def _fmt(value: float) -> str:
    return f"{value:g}"


def _macros(kcal: float, protein: float, fat: float, carbs: float) -> str:
    return f"{_fmt(kcal)} ккал · Б {_fmt(protein)} г · Ж {_fmt(fat)} г · У {_fmt(carbs)} г"


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.application.bot_data["storage"].ensure_user(_user_id(update))
    await update.effective_message.reply_text(WELCOME, parse_mode="HTML")


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(HELP, parse_mode="HTML")


async def show_today(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    entries, totals = storage.today(user_id)
    user = storage.get_user(user_id)
    if not entries:
        message = "Пока сегодня ничего не записано. Напиши, например: <b>банан 120 г</b>."
    else:
        lines = [f"<b>Сегодня · {user['timezone']}</b>"]
        for entry in entries:
            lines.append(f"• {html.escape(entry.name)} — {_fmt(entry.grams)} г · {_fmt(entry.kcal)} ккал")
        lines.append("")
        lines.append(f"<b>Итого:</b> {_macros(*totals)}")
        targets = (user["target_kcal"], user["target_protein"], user["target_fat"], user["target_carbs"])
        if any(value is not None for value in targets):
            labels = ("ккал", "Б", "Ж", "У")
            lines.append("<b>Цели:</b> " + " · ".join(f"{label} {_fmt(target) if target is not None else '—'}" for label, target in zip(labels, targets)))
        message = "\n".join(lines)
    await update.effective_message.reply_text(message, parse_mode="HTML")


async def undo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    entry = context.application.bot_data["storage"].undo_today(_user_id(update))
    if entry is None:
        await update.effective_message.reply_text("Сегодня пока нечего удалять.")
        return
    await update.effective_message.reply_text(f"Удалено: {entry.name}, {_fmt(entry.grams)} г.\nПосмотри обновлённый итог: /today")


async def set_target(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if len(context.args) != 4:
        await update.effective_message.reply_text("Формат: /target калории белки жиры углеводы\nНапример: /target 2000 120 70 220")
        return
    try:
        values = [float(value.replace(",", ".")) for value in context.args]
        if any(value <= 0 or value > 100000 for value in values):
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text("Укажи четыре положительных числа: ккал, белки, жиры, углеводы.")
        return
    context.application.bot_data["storage"].set_targets(_user_id(update), *values)
    await update.effective_message.reply_text("Цели сохранены. Посмотреть прогресс можно командой /today.")


async def reminder(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if len(context.args) != 1:
        current = context.application.bot_data["storage"].get_user(_user_id(update))["reminder_time"]
        state = f"Сейчас: {current}." if current else "Сейчас напоминание выключено."
        await update.effective_message.reply_text(f"{state}\nУстановить: /reminder 21:00\nВыключить: /reminder off")
        return
    value = context.args[0].lower()
    storage: Storage = context.application.bot_data["storage"]
    if value in {"off", "выкл", "выключить"}:
        storage.set_reminder(_user_id(update), None)
        await update.effective_message.reply_text("Вечернее напоминание выключено.")
        return
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        await update.effective_message.reply_text("Укажи время в формате ЧЧ:ММ, например /reminder 21:00, или /reminder off.")
        return
    storage.set_reminder(_user_id(update), value)
    timezone_name = storage.get_user(_user_id(update))["timezone"]
    await update.effective_message.reply_text(f"Готово! Напомню ежедневно в {value} ({timezone_name}).")


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    pending = context.application.bot_data.setdefault("pending_scans", {})
    if pending.pop(_user_id(update), None):
        await update.effective_message.reply_text("Ожидание веса упаковки отменено.")
    else:
        await update.effective_message.reply_text("Сейчас нечего отменять.")


async def set_timezone(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if len(context.args) != 1:
        current = context.application.bot_data["storage"].get_user(_user_id(update))["timezone"]
        await update.effective_message.reply_text(f"Текущий часовой пояс: {current}.\nПример: /timezone Asia/Novosibirsk")
        return
    name = context.args[0]
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        await update.effective_message.reply_text("Не нашёл такую зону IANA. Пример: Asia/Novosibirsk или Europe/Moscow.")
        return
    context.application.bot_data["storage"].set_timezone(_user_id(update), name)
    await update.effective_message.reply_text(f"Часовой пояс установлен: {name}.")


def _serving_grams(food: Food, grams: float | None, pieces: float | None = None) -> float:
    if grams is not None:
        return grams
    serving = food.default_grams or 100.0
    return serving * (pieces if pieces is not None else 1)


def _save_food(storage: Storage, user_id: int, food: Food, grams: float):
    return storage.add_entry(user_id, food.name, grams, scale_nutrients(food, grams))


async def _offer_foods(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    foods: list[Food],
    grams: float | None,
    original: str,
    pieces: float | None = None,
) -> None:
    if not foods:
        await update.effective_message.reply_text(
            "Не нашёл продукт с полными данными КБЖУ. Попробуй уточнить название или отправить штрихкод.\n"
            "Например: «творог 5% 150 г»."
        )
        return
    key = secrets.token_hex(3)
    pending = context.application.bot_data.setdefault("pending", {})
    now = time.time()
    for pending_key, pending_value in list(pending.items()):
        if now - pending_value.get("created_at", 0) > 3600:
            pending.pop(pending_key, None)
    weights = [_serving_grams(food, grams, pieces) for food in foods]
    pending[(update.effective_user.id, key)] = {"foods": foods, "weights": weights, "original": original, "created_at": now}
    buttons = []
    for index, (food, weight) in enumerate(zip(foods, weights)):
        macros = scale_nutrients(food, weight)
        title = food.name[:38]
        label = f"{title} · {_fmt(weight)} г · {_fmt(macros[0])} ккал"
        buttons.append([InlineKeyboardButton(label[:60], callback_data=f"pick:{key}:{index}")])
    buttons.append([InlineKeyboardButton("Отмена", callback_data=f"cancel:{key}")])
    msg = f"Нашёл варианты для <b>{html.escape(original[:100])}</b>. Выбери продукт; вес указан на кнопке:"
    await update.effective_message.reply_text(msg, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(buttons))


def _is_weight_correction(raw: str, request) -> bool:
    if request.grams is None:
        return False
    query = request.query.lower().replace("ё", "е").strip()
    return query.startswith(("так он", "он", "это", "там", "вес", "исправь", "на самом деле"))


async def _record_barcode_food(update: Update, context: ContextTypes.DEFAULT_TYPE, food: Food, code: str) -> None:
    storage: Storage = context.application.bot_data["storage"]
    user_id = _user_id(update)
    if food.package_grams is not None:
        entry = _save_food(storage, user_id, food, food.package_grams)
        await update.effective_message.reply_text(
            f"Записал по штрихкоду {code}: {entry.name} — {_fmt(entry.grams)} г (вес упаковки из каталога).\n"
            f"{_macros(entry.kcal, entry.protein, entry.fat, entry.carbs)}\n\nИтог дня: /today"
        )
        return
    context.application.bot_data.setdefault("pending_scans", {})[user_id] = food
    await update.effective_message.reply_text(
        f"Нашёл: {food.name}. В каталоге не указан вес упаковки. Напиши её вес, например «130 г», "
        "и я запишу продукт. Отменить: /cancel."
    )


async def find_food(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    raw = (message.text or "").strip()
    request = parse_food_request(raw)
    if request.grams is not None and (request.grams <= 0 or request.grams > 50000):
        await message.reply_text("Проверь вес: укажи число больше 0 и не более 50 000 г.")
        return
    user_id = _user_id(update)
    pending_scans = context.application.bot_data.setdefault("pending_scans", {})
    pending_food = pending_scans.get(user_id)
    filler = request.query.lower().replace("ё", "е").strip()
    if pending_food and request.grams is not None and (
        not filler or filler in {"так он", "он", "это", "там", "вес", "да он", "его"} or filler.startswith("на самом деле")
    ):
        pending_scans.pop(user_id, None)
        entry = _save_food(context.application.bot_data["storage"], user_id, pending_food, request.grams)
        await message.reply_text(
            f"Записал: {entry.name} — {_fmt(entry.grams)} г.\n"
            f"{_macros(entry.kcal, entry.protein, entry.fat, entry.carbs)}\n\nИтог дня: /today"
        )
        return

    if _is_weight_correction(raw, request):
        entry = context.application.bot_data["storage"].correct_last_today_grams(user_id, request.grams)
        if entry:
            await message.reply_text(
                f"Исправил последнюю запись: {entry.name} — {_fmt(entry.grams)} г.\n"
                f"{_macros(entry.kcal, entry.protein, entry.fat, entry.carbs)}\n\nИтог дня: /today"
            )
            return

    if raw.isdigit() and 8 <= len(raw) <= 14:
        food = await context.application.bot_data["catalog"].barcode(raw)
        if not food:
            await message.reply_text("Не нашёл этот штрихкод или у продукта нет полного КБЖУ в каталоге. Попробуй поискать по названию.")
            return
        await _record_barcode_food(update, context, food, raw)
        return

    if pending_food:
        pending_scans.pop(user_id, None)

    if not request.query:
        await message.reply_text("Напиши название продукта, например: гречка варёная 180 г.")
        return
    foods = await context.application.bot_data["catalog"].search(request.query)
    await _offer_foods(update, context, foods, request.grams, raw, request.pieces)


async def choose_food(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    action, key, *parts = query.data.split(":")
    pending = context.application.bot_data.setdefault("pending", {})
    item = pending.get((query.from_user.id, key))
    if action == "cancel":
        pending.pop((query.from_user.id, key), None)
        await query.edit_message_text("Поиск отменён.")
        return
    if not item:
        await query.edit_message_text("Эта карточка уже устарела. Отправь продукт ещё раз.")
        return
    index = int(parts[0])
    foods: list[Food] = item["foods"]
    if index < 0 or index >= len(foods):
        await query.edit_message_text("Не удалось выбрать продукт. Попробуй поискать ещё раз.")
        return
    food = foods[index]
    grams = item["weights"][index]
    nutrients = scale_nutrients(food, grams)
    entry = context.application.bot_data["storage"].add_entry(query.from_user.id, food.name, grams, nutrients)
    pending.pop((query.from_user.id, key), None)
    await query.edit_message_text(
        f"Записал: {entry.name} — {_fmt(grams)} г\n{_macros(*nutrients)}\n\nИтог дня: /today"
    )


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
    photos = update.effective_message.photo
    photo = await context.bot.get_file(photos[-1].file_id)
    image_bytes = bytes(await photo.download_as_bytearray())
    code = await asyncio.to_thread(_decode_barcode, image_bytes)
    if not code:
        await update.effective_message.reply_text("Не удалось прочитать штрихкод. Пришли чёткое фото прямо сверху или отправь цифры под штрихкодом текстом.")
        return
    food = await context.application.bot_data["catalog"].barcode(code)
    if not food:
        await update.effective_message.reply_text(f"Штрихкод {code} прочитан, но продукт не найден в каталоге или у него нет полного КБЖУ.")
        return
    await _record_barcode_food(update, context, food, code)


async def reminder_loop(application: Application) -> None:
    storage: Storage = application.bot_data["storage"]
    while True:
        now = datetime.now(timezone.utc)
        for user in storage.users_due_for_reminder(now):
            day = now.astimezone(ZoneInfo(user["timezone"])).date().isoformat()
            try:
                await application.bot.send_message(
                    chat_id=user["user_id"],
                    text="Вечерний чек-ин 🌙 Если ещё не записал(а) еду за сегодня — отправь продукты сообщением. Итог: /today",
                )
            except TelegramError as exc:
                logger.info("Could not send reminder to %s: %s", user["user_id"], exc)
            finally:
                storage.mark_reminder_sent(user["user_id"], day)
        await asyncio.sleep(30)


async def post_init(application: Application) -> None:
    load_dotenv()
    database_path = os.getenv("DATABASE_PATH", "data/bot.sqlite3")
    Path(database_path).parent.mkdir(parents=True, exist_ok=True)
    application.bot_data["storage"] = Storage(database_path, os.getenv("DEFAULT_TIMEZONE", "Asia/Novosibirsk"))
    application.bot_data["catalog"] = FoodCatalog(os.getenv("OFF_USER_AGENT", "KBJU Telegram Bot/1.0"))
    application.bot_data["pending"] = {}
    application.bot_data["pending_scans"] = {}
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
    application.add_handler(CommandHandler("cancel", cancel))
    application.add_handler(CommandHandler("target", set_target))
    application.add_handler(CommandHandler("reminder", reminder))
    application.add_handler(CommandHandler("timezone", set_timezone))
    application.add_handler(CallbackQueryHandler(choose_food, pattern=r"^(pick|cancel):"))
    application.add_handler(MessageHandler(filters.PHOTO, photo_barcode))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, find_food))
    application.add_error_handler(on_error)
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()

"""Sprint tests: /setup wizard, /day + /add back-dating, /lang, /waterreminder,
stats periods with comparison, catalog rate limit, reminder_tick, i18n parity."""

import time
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from telegram.error import TelegramError
from test_handlers import HandlerTestCase

from bot import handlers
from bot.__main__ import reminder_tick
from bot.achievements import ALL
from bot.card import render_day_card
from bot.i18n import ACHIEVEMENT_DESCS, ACHIEVEMENT_TITLES, EN, RU, t
from bot.storage import Storage


class CountingCatalog:
    def __init__(self):
        self.searches = 0
        self.barcode_calls = 0

    async def search(self, query):
        self.searches += 1
        return []

    async def barcode(self, code):
        self.barcode_calls += 1
        return None


class CalculateTargetTests(unittest.TestCase):
    def test_mifflin_male_cut(self):
        result = handlers.calculate_target("m", 35, 175, 70, "moderate", "cut")
        bmr = 10 * 70 + 6.25 * 175 - 5 * 35 + 5
        self.assertEqual(result["bmr"], round(bmr))
        self.assertEqual(result["kcal"], round(bmr * 1.55 * 0.85 / 10) * 10)
        self.assertEqual(result["kcal"] % 10, 0)
        self.assertEqual(result["protein"], round(70 * 1.8))
        self.assertEqual(result["fat"], round(result["kcal"] * 0.25 / 9))
        self.assertGreater(result["carbs"], 0)

    def test_female_keeps_minus_161(self):
        result = handlers.calculate_target("f", 30, 165, 60, "sedentary", "keep")
        bmr = 10 * 60 + 6.25 * 165 - 5 * 30 - 161
        self.assertEqual(result["bmr"], round(bmr))
        self.assertEqual(result["kcal"], round(bmr * 1.2 * 1.0 / 10) * 10)
        self.assertEqual(result["protein"], round(60 * 1.6))

    def test_goal_ordering(self):
        cut = handlers.calculate_target("m", 30, 180, 80, "light", "cut")
        keep = handlers.calculate_target("m", 30, 180, 80, "light", "keep")
        gain = handlers.calculate_target("m", 30, 180, 80, "light", "gain")
        self.assertLess(cut["kcal"], keep["kcal"])
        self.assertLess(keep["kcal"], gain["kcal"])


class SetupWizardTests(HandlerTestCase):
    async def test_full_wizard_flow(self):
        update = self.update()
        await handlers.setup_command(update, self.context())
        self.assertEqual(self.bot_data["setup"][self.uid]["step"], "sex")
        keyboard = update.effective_message.last[2]["reply_markup"]
        callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]
        self.assertEqual(callbacks, ["setup:sex:m", "setup:sex:f"])

        # Sex → asks age.
        update, callback, context = self.callback("setup:sex:m")
        await handlers.setup_callback(update, context)
        self.assertEqual(self.bot_data["setup"][self.uid]["step"], "age")
        self.assertIn("лет", callback.edited[0][0])

        # Bad age stays on the step.
        update = self.update("abc")
        await handlers.find_food(update, self.context())
        self.assertIn("Возраст", update.effective_message.texts[0])
        self.assertEqual(self.bot_data["setup"][self.uid]["step"], "age")

        # Age → height → weight (comma decimal).
        update = self.update("35")
        await handlers.find_food(update, self.context())
        state = self.bot_data["setup"][self.uid]
        self.assertEqual(state["age"], 35)
        self.assertEqual(state["step"], "height")

        update = self.update("999")
        await handlers.find_food(update, self.context())
        self.assertIn("Рост", update.effective_message.texts[0])

        update = self.update("175")
        await handlers.find_food(update, self.context())
        self.assertEqual(self.bot_data["setup"][self.uid]["step"], "weight")

        update = self.update("70,5")
        await handlers.find_food(update, self.context())
        state = self.bot_data["setup"][self.uid]
        self.assertEqual(state["weight"], 70.5)
        self.assertEqual(state["step"], "activity")
        keyboard = update.effective_message.last[2]["reply_markup"]
        callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]
        self.assertIn("setup:act:moderate", callbacks)

        # Activity → goal buttons.
        update, callback, context = self.callback("setup:act:moderate")
        await handlers.setup_callback(update, context)
        self.assertEqual(self.bot_data["setup"][self.uid]["step"], "goal")
        self.assertIn("Какая цель", callback.edited[0][0])

        # Goal → summary with formula + confirm buttons.
        update, callback, context = self.callback("setup:goal:cut")
        await handlers.setup_callback(update, context)
        state = self.bot_data["setup"][self.uid]
        self.assertEqual(state["step"], "confirm")
        self.assertIn("Миффлин", callback.edited[0][0])
        keyboard = callback.edited[0][1]["reply_markup"]
        callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]
        self.assertEqual(callbacks, ["setup:apply", "setup:cancel"])

        # Apply → targets + profile persisted.
        update, callback, context = self.callback("setup:apply")
        await handlers.setup_callback(update, context)
        user = self.storage.get_user(self.uid)
        self.assertGreater(user["target_kcal"], 0)
        self.assertEqual(user["sex"], "m")
        self.assertEqual(user["age"], 35)
        self.assertEqual(user["height"], 175.0)
        self.assertNotIn(self.uid, self.bot_data["setup"])
        self.assertIn("Цель установлена", callback.edited[0][0])

    async def test_cancel_clears_state(self):
        update = self.update()
        await handlers.setup_command(update, self.context())
        update, callback, context = self.callback("setup:cancel")
        await handlers.setup_callback(update, context)
        self.assertNotIn(self.uid, self.bot_data["setup"])
        self.assertIn("отменён", callback.edited[0][0])


class DayCommandTests(HandlerTestCase):
    def _yesterday(self) -> str:
        return (date.fromisoformat(self.storage.local_date(self.uid)) - timedelta(days=1)).isoformat()

    async def test_shows_past_day_with_navigation(self):
        yesterday = self._yesterday()
        self.storage.add_entry(
            self.uid, "Вчерашний суп", 200, (150, 5, 5, 15), local_date=yesterday, meal="обед"
        )
        update = self.update()
        await handlers.day_command(update, self.context())
        text = update.effective_message.texts[0]
        self.assertIn(yesterday, text)
        self.assertIn("Вчерашний суп", text)
        self.assertIn("прошлый день", text)
        keyboard = update.effective_message.last[2]["reply_markup"]
        callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]
        self.assertIn("day:today", callbacks)
        self.assertTrue(any(cb.startswith("day:") and cb != "day:today" for cb in callbacks))

    async def test_empty_past_day(self):
        update = self.update()
        await handlers.day_command(update, self.context())
        self.assertIn("В этот день записей нет", update.effective_message.texts[0])

    async def test_future_date_rejected(self):
        future = (date.fromisoformat(self.storage.local_date(self.uid)) + timedelta(days=1)).isoformat()
        update = self.update()
        await handlers.day_command(update, self.context(args=[future]))
        self.assertIn("будущее", update.effective_message.texts[0])

    async def test_bad_date_rejected(self):
        update = self.update()
        await handlers.day_command(update, self.context(args=["not-a-date"]))
        self.assertIn("Неверная дата", update.effective_message.texts[0])

    async def test_callback_navigates(self):
        yesterday = self._yesterday()
        self.storage.add_entry(self.uid, "Пельмени", 250, (300, 12, 10, 35), local_date=yesterday)
        update, callback, context = self.callback(f"day:{yesterday}")
        await handlers.day_view_callback(update, context)
        self.assertTrue(callback.edited)
        self.assertIn("Пельмени", callback.edited[0][0])
        # And back to today (empty).
        update, callback, context = self.callback("day:today")
        await handlers.day_view_callback(update, context)
        self.assertTrue(callback.edited)


class AddCommandTests(HandlerTestCase):
    def _yesterday(self) -> str:
        return (date.fromisoformat(self.storage.local_date(self.uid)) - timedelta(days=1)).isoformat()

    async def test_backdated_remembered_food(self):
        self.storage.remember_food(
            self.uid,
            "буэно",
            {"name": "Kinder Bueno", "kcal": 563, "protein": 8.5, "fat": 35.4, "carbs": 49.4},
        )
        yesterday = self._yesterday()
        update = self.update()
        await handlers.add_command(update, self.context(args=[yesterday, "буэно"]))
        entries = self.storage.entries_for_date(self.uid, yesterday)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].name, "Kinder Bueno")
        text = update.effective_message.texts[0]
        self.assertIn("задним числом", text)
        self.assertIn("Kinder Bueno", text)
        self.assertIn("День", text)

    async def test_backdated_local_food(self):
        yesterday = self._yesterday()
        update = self.update()
        await handlers.add_command(update, self.context(args=[yesterday, "банан 100 г"]))
        entries = self.storage.entries_for_date(self.uid, yesterday)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].name, "Банан")
        self.assertAlmostEqual(entries[0].kcal, 89, delta=1)

    async def test_unknown_product_rejected(self):
        yesterday = self._yesterday()
        update = self.update()
        await handlers.add_command(update, self.context(args=[yesterday, "кракозябра"]))
        self.assertEqual(self.storage.entries_for_date(self.uid, yesterday), [])
        text = update.effective_message.texts[0]
        self.assertIn("Задним числом", text)

    async def test_usage_and_future(self):
        update = self.update()
        await handlers.add_command(update, self.context())
        self.assertIn("/add", update.effective_message.texts[0])
        future = (date.fromisoformat(self.storage.local_date(self.uid)) + timedelta(days=1)).isoformat()
        update = self.update()
        await handlers.add_command(update, self.context(args=[future, "банан"]))
        self.assertIn("будущее", update.effective_message.texts[0])


class LangCommandTests(HandlerTestCase):
    async def test_switch_to_english_and_back(self):
        update = self.update()
        await handlers.lang_command(update, self.context(args=["en"]))
        self.assertEqual(self.storage.get_user(self.uid)["lang"], "en")
        self.assertIn("English", update.effective_message.texts[0])

        update = self.update()
        await handlers.show_today(update, self.context())
        text = update.effective_message.texts[0]
        self.assertIn("Today", text)
        self.assertNotIn("Сегодня", text)

        update = self.update()
        await handlers.lang_command(update, self.context(args=["ru"]))
        self.assertEqual(self.storage.get_user(self.uid)["lang"], "ru")
        self.assertIn("русский", update.effective_message.texts[0])

    async def test_invalid_lang(self):
        update = self.update()
        await handlers.lang_command(update, self.context(args=["de"]))
        self.assertIn("Формат", update.effective_message.texts[0])
        self.assertEqual(self.storage.get_user(self.uid)["lang"], "ru")


class WaterReminderCommandTests(HandlerTestCase):
    async def test_set_status_and_off(self):
        update = self.update()
        await handlers.waterreminder_command(update, self.context(args=["13:00"]))
        self.assertEqual(self.storage.get_user(self.uid)["water_reminder"], "13:00")
        self.assertIn("13:00", update.effective_message.texts[0])

        update = self.update()
        await handlers.waterreminder_command(update, self.context())
        self.assertIn("13:00", update.effective_message.texts[0])

        update = self.update()
        await handlers.waterreminder_command(update, self.context(args=["off"]))
        self.assertIsNone(self.storage.get_user(self.uid)["water_reminder"])
        self.assertIn("выключено", update.effective_message.texts[0])

    async def test_invalid_time(self):
        update = self.update()
        await handlers.waterreminder_command(update, self.context(args=["25:99"]))
        self.assertIn("/waterreminder 13:00", update.effective_message.texts[0])
        self.assertIsNone(self.storage.get_user(self.uid)["water_reminder"])


class StatsPeriodTests(HandlerTestCase):
    async def test_compare_line_and_buttons(self):
        today = self.storage.local_date(self.uid)
        prev_day = (date.fromisoformat(today) - timedelta(days=10)).isoformat()
        self.storage.add_entry(self.uid, "Прошлый", 100, (1000, 0, 0, 0), local_date=prev_day)
        self.storage.add_entry(self.uid, "Сегодняшний", 100, (1500, 0, 0, 0))
        update = self.update()
        await handlers.stats_command(update, self.context())
        text = update.effective_message.texts[0]
        self.assertIn("Статистика", text)
        self.assertIn("К прошлому периоду", text)
        keyboard = update.effective_message.last[2]["reply_markup"]
        callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]
        self.assertEqual(callbacks, ["stats:7", "stats:30"])

    async def test_month_view_switches_in_place(self):
        self.storage.add_entry(self.uid, "Банан", 100, (89, 1.1, 0.3, 22.8))
        self.storage.set_weight(self.uid, 75.0)
        with self.storage._connect() as db:
            past = (date.today() - timedelta(days=15)).isoformat()
            db.execute(
                "INSERT INTO weight_logs(user_id,local_date,weight,logged_at) VALUES(?,?,?,?)",
                (self.uid, past, 76.5, f"{past}T08:00:00+00:00"),
            )
        update, callback, context = self.callback("stats:30")
        await handlers.stats_view(update, context)
        text = callback.edited[0][0]
        self.assertIn("30 дней", text)
        self.assertIn("Ккал/день", text)  # sparkline instead of bars
        self.assertIn("→", text)  # weight sparkline (2+ points)

    async def test_month_via_command_argument(self):
        update = self.update()
        await handlers.stats_command(update, self.context(args=["month"]))
        self.assertIn("30 дней", update.effective_message.texts[0])


class RateLimitTests(HandlerTestCase):
    async def test_throttled_search_skips_catalog(self):
        self.bot_data["catalog"] = CountingCatalog()
        self.bot_data["search_hits"] = {self.uid: [time.time()] * 8}
        update = self.update("банан")
        await handlers.find_food(update, self.context())
        self.assertEqual(self.bot_data["catalog"].searches, 0)
        # Fuzzy fallback still answers (approximate) or the limit notice is shown.
        text = update.effective_message.texts[0]
        self.assertTrue("оценка" in text or "Слишком много" in text, text)

    async def test_under_limit_hits_catalog(self):
        catalog = CountingCatalog()
        self.bot_data["catalog"] = catalog
        update = self.update("банан")
        await handlers.find_food(update, self.context())
        self.assertEqual(catalog.searches, 1)
        self.assertIn("Нашёл варианты", update.effective_message.texts[0])

    async def test_barcode_throttled(self):
        self.bot_data["catalog"] = CountingCatalog()
        self.bot_data["search_hits"] = {self.uid: [time.time()] * 8}
        update = self.update("4601234567890")
        await handlers.find_food(update, self.context())
        self.assertEqual(self.bot_data["catalog"].barcode_calls, 0)
        self.assertIn("Слишком много", update.effective_message.texts[0])


class TodayHintTests(HandlerTestCase):
    async def test_hint_when_evening_reminder_off(self):
        self.storage.add_entry(self.uid, "Банан", 100, (89, 1.1, 0.3, 22.8))
        update = self.update()
        await handlers.show_today(update, self.context())
        self.assertIn("/reminder 21:00", update.effective_message.texts[0])

    async def test_no_hint_when_reminder_on(self):
        self.storage.set_reminder(self.uid, "21:00")
        self.storage.add_entry(self.uid, "Банан", 100, (89, 1.1, 0.3, 22.8))
        update = self.update()
        await handlers.show_today(update, self.context())
        self.assertNotIn("/reminder 21:00", update.effective_message.texts[0])

    async def test_macro_bars_in_today(self):
        self.storage.set_targets(self.uid, 2000, 120, 70, 220)
        self.storage.add_entry(self.uid, "Банан", 100, (89, 1.1, 0.3, 22.8))
        update = self.update()
        await handlers.show_today(update, self.context())
        text = update.effective_message.texts[0]
        self.assertIn("Б 1.1/120", text)
        self.assertIn("Ж 0.3/70", text)


class ResetTests(HandlerTestCase):
    def _seed(self, full: bool = False) -> None:
        self.storage.add_entry(self.uid, "Банан", 100, (89, 1.1, 0.3, 22.8))
        self.storage.add_entry(self.uid, "Каша", 150, (110, 4, 2, 18))
        self.storage.set_targets(self.uid, 2000, 120, 70, 220)
        self.storage.set_weight(self.uid, 80.0)
        if full:
            self.storage.set_lang(self.uid, "en")
            self.storage.set_profile(self.uid, "m", 30, 180)
            self.storage.add_water(self.uid, self.storage.local_date(self.uid), 3)
            self.storage.add_achievements(self.uid, ["first_log"])
            self.storage.remember_food(
                self.uid, "буэно", {"name": "Kinder Bueno", "kcal": 563, "protein": 8.5, "fat": 35.4, "carbs": 49.4}
            )
            self.storage.save_recipe(self.uid, "суп", 2, (100, 5, 5, 10), [("Вода", 1000.0, 0.0, 0.0, 0.0, 0.0)])

    async def test_reset_menu_and_entries_scope(self):
        self._seed()
        update = self.update()
        await handlers.reset_command(update, self.context())
        self.assertIn("Что удалить", update.effective_message.texts[0])
        keyboard = update.effective_message.last[2]["reply_markup"]
        callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]
        self.assertEqual(callbacks, ["reset:entries", "reset:all", "reset:cancel"])

        update, callback, context = self.callback("reset:entries")
        await handlers.reset_confirm(update, context)
        entries, _ = self.storage.today(self.uid)
        self.assertEqual(entries, [])
        user = self.storage.get_user(self.uid)
        self.assertEqual(user["target_kcal"], 2000)  # goals kept
        self.assertEqual(self.storage.latest_weight(self.uid)[0], 80.0)  # weight kept
        self.assertIn("Удалено записей еды: 2", callback.edited[0][0])

    async def test_reset_all_keeps_profile(self):
        self._seed(full=True)
        update, callback, context = self.callback("reset:all")
        await handlers.reset_confirm(update, context)
        entries, _ = self.storage.today(self.uid)
        self.assertEqual(entries, [])
        self.assertEqual(self.storage.get_water(self.uid, self.storage.local_date(self.uid)), 0)
        self.assertIsNone(self.storage.latest_weight(self.uid))
        self.assertEqual(self.storage.achievement_keys(self.uid), set())
        self.assertEqual(self.storage.list_recipes(self.uid), [])
        self.assertIsNone(self.storage.recall_food(self.uid, "буэно"))
        user = self.storage.get_user(self.uid)
        self.assertEqual(user["lang"], "en")  # settings kept
        self.assertEqual(user["target_kcal"], 2000)
        self.assertEqual((user["sex"], user["age"]), ("m", 30))
        # The user switched to English in the seed — the confirmation is localized too.
        self.assertIn("Full reset", callback.edited[0][0])

    async def test_reset_cancel(self):
        self._seed()
        update, callback, context = self.callback("reset:cancel")
        await handlers.reset_confirm(update, context)
        entries, _ = self.storage.today(self.uid)
        self.assertEqual(len(entries), 2)
        self.assertIn("Отменено", callback.edited[0][0])

    async def test_quick_text_opens_reset_menu(self):
        self._seed()
        update = self.update("сброс")
        await handlers.find_food(update, self.context())
        self.assertIn("Что удалить", update.effective_message.texts[0])


class UndoButtonTests(HandlerTestCase):
    async def test_undo_button_removes_last_entry(self):
        self.storage.add_entry(self.uid, "Банан", 100, (89, 1.1, 0.3, 22.8))
        update, callback, context = self.callback("undo:last")
        await handlers.undo_last(update, context)
        entries, _ = self.storage.today(self.uid)
        self.assertEqual(entries, [])
        self.assertIn("Удалил", callback.edited[0][0])
        self.assertIn("Банан", callback.edited[0][0])

    async def test_undo_button_on_empty_day(self):
        update, callback, context = self.callback("undo:last")
        await handlers.undo_last(update, context)
        self.assertTrue(callback.answers)
        self.assertIn("нечего удалять", callback.answers[0])

    async def test_log_reply_carries_undo_button(self):
        self.storage.remember_food(
            self.uid, "буэно", {"name": "Kinder Bueno", "kcal": 563, "protein": 8.5, "fat": 35.4, "carbs": 49.4}
        )
        update = self.update("буэно")
        await handlers.find_food(update, self.context())
        reply_markup = update.effective_message.last[2].get("reply_markup")
        self.assertIsNotNone(reply_markup)
        callbacks = [button.callback_data for row in reply_markup.inline_keyboard for button in row]
        self.assertIn("undo:last", callbacks)


class FreqButtonTests(HandlerTestCase):
    async def test_frequent_staple_shown_without_duplicates(self):
        for _ in range(5):
            self.storage.add_entry(self.uid, "Гречка", 100, (100, 4, 2, 18))
        self.storage.add_entry(self.uid, "Овсянка", 100, (88, 3, 2, 15))
        self.storage.add_entry(self.uid, "Кофе", 100, (5, 0, 0, 0))
        self.storage.add_entry(self.uid, "Банан", 100, (89, 1, 0, 23))
        update = self.update()
        await handlers.show_today(update, self.context())
        keyboard = update.effective_message.last[2]["reply_markup"]
        rows = [[(button.callback_data, button.text) for button in row] for row in keyboard.inline_keyboard]
        flat = [callback for row in rows for callback, _text in row]
        # 🔁 row: three most recent distinct names.
        self.assertIn("again:Банан", flat)
        # 🍽 row: the all-time staple that is not already in 🔁.
        freq_rows = [row for row in rows if any(text.startswith("🍽") for _cb, text in row)]
        self.assertTrue(freq_rows, rows)
        self.assertTrue(any(cb == "again:Гречка" for cb, _text in freq_rows[0]))
        # No duplicate buttons.
        self.assertEqual(len(flat), len(set(flat)))


class BatchUndoTests(HandlerTestCase):
    async def test_multi_log_undo_all(self):
        self.storage.remember_food(
            self.uid, "хлеб", {"name": "Хлеб ржаной", "kcal": 200, "protein": 7, "fat": 1, "carbs": 40}
        )
        self.storage.remember_food(
            self.uid, "чай", {"name": "Чай с сахаром", "kcal": 40, "protein": 0, "fat": 0, "carbs": 10}
        )
        update = self.update("хлеб и чай")
        await handlers.find_food(update, self.context())
        entries, _ = self.storage.today(self.uid)
        self.assertEqual(len(entries), 2)
        reply_markup = update.effective_message.last[2].get("reply_markup")
        self.assertIsNotNone(reply_markup)
        callbacks = [button.callback_data for row in reply_markup.inline_keyboard for button in row]
        batch = [cb for cb in callbacks if cb.startswith("undob:")]
        self.assertEqual(len(batch), 1)

        update, callback, context = self.callback(batch[0])
        await handlers.undo_batch(update, context)
        entries, _ = self.storage.today(self.uid)
        self.assertEqual(entries, [])
        self.assertIn("поз", callback.edited[0][0])

    async def test_expired_batch_is_graceful(self):
        update, callback, context = self.callback("undob:deadbeef")
        await handlers.undo_batch(update, context)
        self.assertTrue(callback.answers)
        self.assertIn("отменено", callback.answers[0])


class ChartTests(HandlerTestCase):
    async def test_chart_renders_png(self):
        self.storage.add_entry(self.uid, "Банан", 100, (89, 1.1, 0.3, 22.8))
        yesterday = (date.fromisoformat(self.storage.local_date(self.uid)) - timedelta(days=1)).isoformat()
        self.storage.add_entry(self.uid, "Каша", 150, (110, 4, 2, 18), local_date=yesterday)
        update = self.update()
        await handlers.chart_command(update, self.context())
        kind, photo, kwargs = update.effective_message.last
        self.assertEqual(kind, "photo")
        payload = photo.read()
        self.assertTrue(payload.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(len(payload), 5000)
        self.assertIn("Калории", kwargs.get("caption") or "")

    async def test_chart_quick_action(self):
        update = self.update("график")
        await handlers.find_food(update, self.context())
        kind, _photo, _kwargs = update.effective_message.last
        self.assertEqual(kind, "photo")


class MoreMenuTests(HandlerTestCase):
    async def test_menu_opens_and_runs_chart(self):
        update = self.update("ещё")
        await handlers.find_food(update, self.context())
        text = update.effective_message.texts[0]
        self.assertIn("Быстрые команды", text)
        reply_markup = update.effective_message.last[2]["reply_markup"]
        callbacks = [button.callback_data for row in reply_markup.inline_keyboard for button in row]
        for expected in ("cmd:setup", "cmd:chart", "cmd:reset", "cmd:lang", "cmd:close"):
            self.assertIn(expected, callbacks)

        update, callback, context = self.callback("cmd:chart")
        await handlers.more_menu(update, context)
        kind, _photo, _kwargs = update.effective_message.last
        self.assertEqual(kind, "photo")

    async def test_setup_via_menu(self):
        update, callback, context = self.callback("cmd:setup")
        await handlers.more_menu(update, context)
        self.assertTrue(update.effective_message.texts)
        self.assertIn("Твой пол", update.effective_message.texts[0])
        self.assertIn(self.uid, self.bot_data["setup"])

    async def test_language_via_menu(self):
        update, callback, context = self.callback("cmd:lang")
        await handlers.more_menu(update, context)
        reply_markup = callback.edited[0][1]["reply_markup"]
        callbacks = [button.callback_data for row in reply_markup.inline_keyboard for button in row]
        self.assertIn("cmd:setlang:en", callbacks)

        update, callback, context = self.callback("cmd:setlang:en")
        await handlers.more_menu(update, context)
        self.assertEqual(self.storage.get_user(self.uid)["lang"], "en")
        self.assertIn("English", callback.edited[0][0])

    async def test_close_menu(self):
        update, callback, context = self.callback("cmd:close")
        await handlers.more_menu(update, context)
        self.assertIn("закрыто", callback.edited[0][0])


class I18nParityTests(unittest.TestCase):
    def test_ru_en_key_sets_match(self):
        self.assertEqual(set(RU), set(EN))

    def test_achievement_tables_cover_catalog(self):
        keys = {key for key, _emoji in ALL}
        self.assertEqual(keys, set(ACHIEVEMENT_TITLES))
        self.assertEqual(keys, set(ACHIEVEMENT_DESCS))

    def test_missing_key_falls_back(self):
        self.assertEqual(t("no.such.key", "en"), "no.such.key")

    def test_missing_kwargs_do_not_crash(self):
        self.assertIsInstance(t("fmt.total", "ru"), str)
        self.assertIsInstance(t("setup.summary", "en"), str)


class CardLangTests(unittest.TestCase):
    def test_english_card_renders(self):
        payload = render_day_card(
            day="2026-12-19",
            totals=(1500.0, 60.0, 40.0, 200.0),
            target=2000,
            entries=[("Banana", 120)],
            water=(2, 8),
            streak=3,
            weight=70.1,
            badges=2,
            lang="en",
        )
        self.assertTrue(payload.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(len(payload), 5000)


class FakeBackgroundBot:
    def __init__(self, fail: bool = False):
        self.sent: list[tuple[int, str]] = []
        self.fail = fail

    async def send_message(self, chat_id, text, parse_mode=None):
        if self.fail:
            raise TelegramError("boom")
        self.sent.append((chat_id, text))


class BackgroundReminderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        import tempfile

        self._tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(str(Path(self._tmp.name) / "bg.sqlite3"), "UTC")
        self.app = SimpleNamespace(bot_data={"storage": self.storage}, bot=FakeBackgroundBot())

    def tearDown(self):
        self._tmp.cleanup()

    async def test_evening_reminder_sent_once(self):
        self.storage.ensure_user(1)
        self.storage.set_reminder(1, "12:00")
        now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
        await reminder_tick(self.app, now)
        self.assertEqual(len(self.app.bot.sent), 1)
        self.assertIn("Вечерний чек-ин", self.app.bot.sent[0][1])
        self.assertEqual(self.storage.get_user(1)["reminder_sent_date"], "2026-12-18")
        await reminder_tick(self.app, now)
        self.assertEqual(len(self.app.bot.sent), 1)  # marked — no duplicate

    async def test_evening_reminder_not_due(self):
        self.storage.ensure_user(1)
        self.storage.set_reminder(1, "12:00")
        await reminder_tick(self.app, datetime(2026, 12, 18, 12, 1, tzinfo=UTC))
        self.assertEqual(self.app.bot.sent, [])

    async def test_water_reminder_sent_once(self):
        self.storage.ensure_user(1)
        self.storage.set_water_reminder(1, "13:00")
        now = datetime(2026, 12, 18, 13, 0, tzinfo=UTC)
        await reminder_tick(self.app, now)
        self.assertEqual(len(self.app.bot.sent), 1)
        self.assertIn("стакан воды", self.app.bot.sent[0][1])
        self.assertEqual(self.storage.get_user(1)["water_reminder_sent_date"], "2026-12-18")
        await reminder_tick(self.app, now)
        self.assertEqual(len(self.app.bot.sent), 1)

    async def test_weekly_report_sunday_evening(self):
        self.storage.ensure_user(1)
        sunday = datetime(2026, 12, 20, 21, 0, tzinfo=UTC)
        await reminder_tick(self.app, sunday)
        self.assertEqual(len(self.app.bot.sent), 1)
        self.assertIn("недельный отчёт", self.app.bot.sent[0][1])
        await reminder_tick(self.app, sunday)
        self.assertEqual(len(self.app.bot.sent), 1)
        # Monday: nothing.
        await reminder_tick(self.app, datetime(2026, 12, 21, 21, 0, tzinfo=UTC))
        self.assertEqual(len(self.app.bot.sent), 1)

    async def test_telegram_error_is_swallowed_and_marked(self):
        self.storage.ensure_user(1)
        self.storage.set_reminder(1, "12:00")
        self.app.bot = FakeBackgroundBot(fail=True)
        now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
        await reminder_tick(self.app, now)  # must not raise
        self.assertEqual(self.storage.get_user(1)["reminder_sent_date"], "2026-12-18")


if __name__ == "__main__":
    unittest.main()

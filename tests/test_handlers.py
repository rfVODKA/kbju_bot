import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from bot import handlers
from bot.storage import Storage


class FakeUser:
    def __init__(self, user_id: int):
        self.id = user_id


class FakeMessage:
    def __init__(self, text: str = "", document=None):
        self.text = text
        self.document = document
        self.replies: list[tuple] = []

    async def reply_text(self, text, **kwargs):
        self.replies.append(("text", text, kwargs))

    async def reply_document(self, document=None, caption=None, **kwargs):
        self.replies.append(("document", document, {"caption": caption, **kwargs}))

    async def reply_photo(self, photo=None, caption=None, **kwargs):
        self.replies.append(("photo", photo, {"caption": caption, **kwargs}))

    @property
    def texts(self) -> list[str]:
        return [payload for kind, payload, _ in self.replies if kind == "text"]

    @property
    def last(self):
        return self.replies[-1] if self.replies else None


class FakeUpdate:
    def __init__(self, text: str = "", user_id: int = 1):
        self.effective_message = FakeMessage(text)
        self.effective_user = FakeUser(user_id)
        self.callback_query = None
        self.inline_query = None


class FakeCallback:
    def __init__(self, data: str, user_id: int = 1):
        self.data = data
        self.from_user = FakeUser(user_id)
        self.answers: list[str | None] = []
        self.edited: list[tuple[str, dict]] = []

    async def answer(self, text=None, **kwargs):
        self.answers.append(text)

    async def edit_message_text(self, text, **kwargs):
        self.edited.append((text, kwargs))


class FakeInlineQuery:
    def __init__(self, query: str, user_id: int = 1):
        self.query = query
        self.from_user = FakeUser(user_id)
        self.results = None
        self.kwargs: dict = {}

    async def answer(self, results, **kwargs):
        self.results = results
        self.kwargs = kwargs


class FakeCatalog:
    async def search(self, query):
        return []

    async def barcode(self, code):
        return None


class FakeContext:
    def __init__(self, bot_data: dict, args: list[str] | None = None):
        self.application = SimpleNamespace(bot_data=bot_data)
        self.args = args or []
        self.bot = None


class HandlerTestCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.bot_data = {
            "storage": Storage(str(Path(self._tmp.name) / "test.sqlite3"), "UTC"),
            "catalog": FakeCatalog(),
            "pending": {},
        }
        self.storage: Storage = self.bot_data["storage"]
        self.uid = 1

    def tearDown(self):
        self._tmp.cleanup()

    def context(self, args=None) -> FakeContext:
        return FakeContext(self.bot_data, args)

    def update(self, text: str = "") -> FakeUpdate:
        return FakeUpdate(text, self.uid)

    def callback(self, data: str) -> tuple[FakeUpdate, FakeCallback, FakeContext]:
        update = self.update()
        callback = FakeCallback(data, self.uid)
        update.callback_query = callback
        return update, callback, self.context()


class TextRoutingTests(HandlerTestCase):
    async def test_quick_action_today(self):
        update = self.update("📊 Итог дня")
        await handlers.find_food(update, self.context())
        self.assertTrue(any("Сегодня" in text for text in update.effective_message.texts))

    async def test_quick_action_help(self):
        update = self.update("❓ Помощь")
        await handlers.find_food(update, self.context())
        self.assertTrue(any("/today" in text for text in update.effective_message.texts))

    async def test_correction_flow(self):
        self.storage.add_entry(self.uid, "Банан", 100, (89, 1.1, 0.3, 22.8))
        update = self.update("не 100, а 130 грамм")
        await handlers.find_food(update, self.context())
        entries, totals = self.storage.today(self.uid)
        self.assertEqual(entries[0].grams, 130)
        self.assertAlmostEqual(totals[0], 115.7, places=1)
        self.assertTrue(any("Исправил" in text for text in update.effective_message.texts))

    async def test_recalled_food_logged_with_meal(self):
        self.storage.remember_food(
            self.uid, "буэно", {"name": "Kinder Bueno", "kcal": 563, "protein": 8.5, "fat": 35.4, "carbs": 49.4}
        )
        update = self.update("обед: буэно")
        await handlers.find_food(update, self.context())
        entries, _ = self.storage.today(self.uid)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].name, "Kinder Bueno")
        self.assertEqual(entries[0].meal, "обед")
        self.assertTrue(any("Записал (запомнил)" in text for text in update.effective_message.texts))

    async def test_multi_items_logged_directly(self):
        update = self.update("2 яйца, хлеб и чай с молоком")
        await handlers.find_food(update, self.context())
        entries, _ = self.storage.today(self.uid)
        self.assertEqual(len(entries), 3)
        self.assertTrue(any("Записал:" in text for text in update.effective_message.texts))

    async def test_empty_text_reply(self):
        update = self.update("!!!")
        await handlers.find_food(update, self.context())
        texts = update.effective_message.texts
        self.assertTrue(any("Напиши название продукта" in text or "Не нашёл продукт" in text for text in texts), texts)


class TodayAndStatsTests(HandlerTestCase):
    async def test_today_groups_by_meal(self):
        self.storage.add_entry(self.uid, "Овсянка, варёная", 200, (142, 5, 2, 24), meal="завтрак")
        self.storage.add_entry(self.uid, "Банан", 120, (107, 1.3, 0.4, 27.4), meal="обед")
        update = self.update()
        await handlers.show_today(update, self.context())
        text = update.effective_message.texts[0]
        self.assertIn("🌅 Завтрак", text)
        self.assertIn("☀️ Обед", text)
        self.assertIn("1. Овсянка", text)
        self.assertIn("2. Банан", text)
        keyboard = update.effective_message.last[2]["reply_markup"]
        rows = [[button.callback_data for button in row] for row in keyboard.inline_keyboard]
        self.assertIn("water:1", rows[0])
        self.assertIn("repeat:ask", rows[-1])

    async def test_stats_with_weight_and_badges(self):
        self.storage.add_entry(self.uid, "Банан", 100, (89, 1.1, 0.3, 22.8))
        self.storage.set_weight(self.uid, 75.5)
        update = self.update()
        await handlers.stats_command(update, self.context())
        text = update.effective_message.texts[0]
        self.assertIn("Статистика", text)
        self.assertIn("⚖️ Вес: 75.5 кг", text)
        self.assertIn("🏅 Достижения:", text)

    async def test_delete_by_screen_number(self):
        self.storage.add_entry(self.uid, "Банан", 100, (89, 1.1, 0.3, 22.8))
        second = self.storage.add_entry(self.uid, "Яблоко", 100, (52, 0.3, 0.2, 13.8))
        update = self.update()
        await handlers.delete_command(update, self.context(args=["1"]))
        entries, _ = self.storage.today(self.uid)
        self.assertEqual([entry.id for entry in entries], [second.id])
        self.assertIsNotNone(self.storage.last_entry_for_name(self.uid, "Яблоко"))

    async def test_edit_by_screen_number(self):
        self.storage.add_entry(self.uid, "Банан", 100, (89, 1.1, 0.3, 22.8))
        update = self.update()
        await handlers.edit_command(update, self.context(args=["1", "150"]))
        entries, totals = self.storage.today(self.uid)
        self.assertEqual(entries[0].grams, 150)
        self.assertAlmostEqual(totals[0], 133.5, places=1)
        self.assertTrue(any("Исправил" in text for text in update.effective_message.texts))

    async def test_weight_command(self):
        update = self.update()
        await handlers.weight_command(update, self.context(args=["75,5"]))
        self.assertEqual(self.storage.latest_weight(self.uid), (75.5, self.storage.local_date(self.uid)))
        self.assertTrue(any("75.5" in text for text in update.effective_message.texts))

    async def test_weight_validation(self):
        update = self.update()
        await handlers.weight_command(update, self.context(args=["500"]))
        self.assertIsNone(self.storage.latest_weight(self.uid))
        self.assertTrue(any("от 20 до 300" in text for text in update.effective_message.texts))


class WaterTests(HandlerTestCase):
    async def test_water_command_plus_limit(self):
        update = self.update()
        await handlers.water_command(update, self.context())
        self.assertEqual(self.storage.get_water(self.uid, self.storage.local_date(self.uid)), 1)
        await handlers.waterlimit_command(update, self.context(args=["12"]))
        self.assertEqual(self.storage.get_user(self.uid)["water_target"], 12)
        await handlers.water_command(update, self.context())
        self.assertTrue(any("/12" in text for text in update.effective_message.texts))

    async def test_water_callback_refreshes_dashboard(self):
        self.storage.add_entry(self.uid, "Банан", 100, (89, 1.1, 0.3, 22.8))
        update, callback, context = self.callback("water:1")
        await handlers.quick_water(update, context)
        self.assertEqual(self.storage.get_water(self.uid, self.storage.local_date(self.uid)), 1)
        self.assertTrue(callback.edited)
        self.assertIn("Вода: 1/", callback.edited[0][0])

    async def test_again_button_logs_last_portion(self):
        self.storage.add_entry(self.uid, "Банан", 120, (107, 1.3, 0.4, 27.4))
        update, callback, context = self.callback("again:Банан")
        await handlers.repeat_last(update, context)
        entries, _ = self.storage.today(self.uid)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[1].grams, 120)
        self.assertTrue(callback.edited)


class CardBackupExportTests(HandlerTestCase):
    async def test_card_is_png(self):
        self.storage.add_entry(self.uid, "Банан", 100, (89, 1.1, 0.3, 22.8))
        update = self.update()
        await handlers.card_command(update, self.context())
        kind, photo, _ = update.effective_message.last
        self.assertEqual(kind, "photo")
        payload = photo.read()
        self.assertTrue(payload.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(len(payload), 5000)

    async def test_card_requires_entries(self):
        update = self.update()
        await handlers.card_command(update, self.context())
        self.assertTrue(any("Сначала запиши" in text for text in update.effective_message.texts))

    async def test_backup_is_json(self):
        self.storage.add_entry(self.uid, "Банан", 100, (89, 1.1, 0.3, 22.8))
        update = self.update()
        await handlers.backup_command(update, self.context())
        kind, document, kwargs = update.effective_message.last
        self.assertEqual(kind, "document")
        data = json.loads(document.read().decode("utf-8"))
        self.assertEqual(data["format"], "kbju-bot-backup/1")
        self.assertEqual(len(data["food_logs"]), 1)
        self.assertTrue(document.name.startswith("kbju_backup_"))

    async def test_export_then_import_roundtrip(self):
        self.storage.add_entry(self.uid, "Банан", 100, (89, 1.1, 0.3, 22.8))
        update = self.update()
        await handlers.export_command(update, self.context())
        kind, document, _ = update.effective_message.last
        self.assertEqual(kind, "document")
        csv_text = document.read().decode("utf-8-sig")
        second_store = Storage(str(Path(self._tmp.name) / "second.sqlite3"), "UTC")
        imported, errors, skipped = handlers.parse_import_csv(second_store, self.uid, csv_text)
        self.assertEqual(imported, 1)
        self.assertEqual(errors, [])
        self.assertEqual(skipped, 0)
        entries, _ = second_store.today(self.uid)
        self.assertEqual(entries[0].name, "Банан")

    def test_import_rejects_bad_rows(self):
        text = "Дата;Время;Продукт;Граммы;Ккал;Белки;Жиры;Углеводы\nnot-a-date;12:00;X;1;1;1;1;1\n2026-12-18;12:00;Банан;100;89;1.1;0.3;22.8\n"
        imported, errors, skipped = handlers.parse_import_csv(self.storage, self.uid, text)
        self.assertEqual(imported, 1)
        self.assertEqual(skipped, 0)
        self.assertEqual(len(errors), 1)
        self.assertIn("строка 2", errors[0])

    def test_import_skips_duplicates(self):
        text = "Дата;Время;Продукт;Граммы;Ккал;Белки;Жиры;Углеводы\n2026-12-18;12:00;Банан;100;89;1.1;0.3;22.8\n"
        first, errors, skipped = handlers.parse_import_csv(self.storage, self.uid, text)
        self.assertEqual((first, errors, skipped), (1, [], 0))
        second, errors, skipped = handlers.parse_import_csv(self.storage, self.uid, text)
        self.assertEqual((second, errors, skipped), (0, [], 1))
        entries, _ = self.storage.today(self.uid)
        if entries:
            self.assertEqual(len(entries), 1)


class RecipeTests(HandlerTestCase):
    async def test_full_recipe_flow(self):
        # 1. Start creation
        update = self.update()
        await handlers.recipe_command(update, self.context(args=["save", "мой", "борщ"]))
        state = self.bot_data["pending"][(self.uid, "recipe")]
        self.assertEqual(state["stage"], "items")
        self.assertTrue(any("состав" in text for text in update.effective_message.texts))

        # 2. Send composition
        update = self.update("банан 100 г")
        await handlers.find_food(update, self.context())
        state = self.bot_data["pending"][(self.uid, "recipe")]
        self.assertEqual(state["stage"], "portions")
        keyboard = update.effective_message.last[2]["reply_markup"]
        callback_data = [button.callback_data for row in keyboard.inline_keyboard for button in row]
        self.assertIn("recipe:recipe:2", callback_data)

        # 3. Choose 2 portions
        update, callback, context = self.callback("recipe:recipe:2")
        await handlers.recipe_apply(update, context)
        recipe = self.storage.get_recipe(self.uid, "мой борщ")
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe["portions"], 2)
        self.assertTrue(any("Сохранил" in text for text, _ in callback.edited))
        self.assertEqual(self.bot_data["pending"], {})

        # 4. List and eat one portion
        update = self.update()
        await handlers.recipe_command(update, self.context(args=["список"]))
        self.assertTrue(any("мой борщ" in text for text in update.effective_message.texts))
        update = self.update()
        await handlers.recipe_command(update, self.context(args=["мой", "борщ"]))
        entries, _ = self.storage.today(self.uid)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].name, "мой борщ")
        self.assertAlmostEqual(entries[0].kcal, 44.5, places=1)  # 89/2
        self.assertTrue(any("Съел" in text for text in update.effective_message.texts))

    async def test_recipe_cancel(self):
        update = self.update()
        await handlers.recipe_command(update, self.context(args=["save", "тест"]))
        update = self.update()
        await handlers.recipe_command(update, self.context(args=["cancel"]))
        self.assertNotIn((self.uid, "recipe"), self.bot_data["pending"])
        self.assertTrue(any("отменено" in text for text in update.effective_message.texts))

    async def test_recipe_unknown_on_eat(self):
        update = self.update()
        await handlers.recipe_command(update, self.context(args=["нет", "такого"]))
        self.assertTrue(any("не найден" in text for text in update.effective_message.texts))


class ReportTests(HandlerTestCase):
    async def test_report_toggle(self):
        update = self.update()
        await handlers.report_command(update, self.context(args=["off"]))
        self.assertEqual(self.storage.get_user(self.uid)["weekly_report"], 0)
        await handlers.report_command(update, self.context())
        self.assertTrue(any("выключен" in text for text in update.effective_message.texts))
        await handlers.report_command(update, self.context(args=["on"]))
        self.assertEqual(self.storage.get_user(self.uid)["weekly_report"], 1)


class InlineTests(HandlerTestCase):
    async def test_inline_returns_article(self):
        inline_query = FakeInlineQuery("банан", self.uid)
        update = self.update()
        update.inline_query = inline_query
        await handlers.inline_search(update, self.context())
        self.assertIsNotNone(inline_query.results)
        self.assertTrue(inline_query.results)
        self.assertEqual(inline_query.kwargs.get("is_personal"), True)
        self.assertIn("Банан", inline_query.results[0].title)

    async def test_inline_empty_query_help(self):
        inline_query = FakeInlineQuery("", self.uid)
        update = self.update()
        update.inline_query = inline_query
        await handlers.inline_search(update, self.context())
        self.assertEqual(inline_query.results[0].title, "Как пользоваться ботом")


if __name__ == "__main__":
    unittest.main()

import tempfile
import unittest
from pathlib import Path

from bot.nutrition import Food, _food_from_product, local_search, parse_food_request, scale_nutrients
from bot.storage import Storage


class ParseTests(unittest.TestCase):
    def test_parses_grams_and_removes_amount(self):
        parsed = parse_food_request("гречка варёная 180 г")
        self.assertEqual(parsed.query, "гречка варёная")
        self.assertEqual(parsed.grams, 180)
        self.assertTrue(parsed.amount_was_given)

    def test_parses_decimal_and_kilograms(self):
        self.assertEqual(parse_food_request("банан 1,5 кг").grams, 1500)
        self.assertEqual(parse_food_request("молоко 250 мл").grams, 250)

    def test_defaults_to_100_grams(self):
        parsed = parse_food_request("банан")
        self.assertEqual(parsed.grams, 100)
        self.assertFalse(parsed.amount_was_given)
        self.assertEqual(parsed.query, "банан")

    def test_local_search(self):
        foods = local_search("гречка")
        self.assertTrue(foods)
        self.assertEqual(foods[0].name, "Гречка, варёная")

    def test_local_search_handles_russian_inflection(self):
        foods = local_search("гречки")
        self.assertTrue(foods)
        self.assertEqual(foods[0].name, "Гречка, варёная")

    def test_scale_nutrients(self):
        food = Food("Тест", 100, 10, 5, 20)
        self.assertEqual(scale_nutrients(food, 150), (150, 15, 7.5, 30))

    def test_open_food_facts_energy_conversion(self):
        food = _food_from_product({
            "product_name": "Продукт",
            "nutriments": {"energy_100g": 418.4, "proteins_100g": 3, "fat_100g": 2, "carbohydrates_100g": 4},
        })
        self.assertIsNotNone(food)
        self.assertEqual(food.kcal, 100)


class StorageTests(unittest.TestCase):
    def test_daily_log_and_undo(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(str(Path(directory) / "test.sqlite3"), "Asia/Novosibirsk")
            entry = store.add_entry(123, "Банан", 100, (89, 1.1, 0.3, 22.8))
            entries, totals = store.today(123)
            self.assertEqual(len(entries), 1)
            self.assertEqual(totals, (89, 1.1, 0.3, 22.8))
            self.assertEqual(store.undo_today(123).id, entry.id)
            self.assertEqual(store.today(123)[0], [])

    def test_preferences_persist(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(str(Path(directory) / "test.sqlite3"), "Asia/Novosibirsk")
            store.set_targets(45, 2000, 120, 70, 220)
            store.set_reminder(45, "21:00")
            user = store.get_user(45)
            self.assertEqual(user["target_kcal"], 2000)
            self.assertEqual(user["reminder_time"], "21:00")


if __name__ == "__main__":
    unittest.main()

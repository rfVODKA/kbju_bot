import tempfile
import unittest
from pathlib import Path

from bot.nutrition import (
    FoodItem,
    fuzzy_best,
    is_mixed_dish,
    local_search,
    local_search_scored,
    parse_correction,
    parse_food_items,
    resolve_grams,
)
from bot.storage import Storage


class MultiItemParseTests(unittest.TestCase):
    def test_splits_multiple_products(self):
        items = parse_food_items("2 яйца, хлеб и чай с молоком")
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0].query, "яйца")
        self.assertEqual(items[0].pieces, 2)
        self.assertEqual(items[1].query, "хлеб")
        self.assertEqual(items[2].query, "чай с молоком")

    def test_banana_and_coffee(self):
        items = parse_food_items("банан и кофе с молоком")
        self.assertEqual([item.query for item in items], ["банан", "кофе с молоком"])

    def test_kinder_bueno_one_bar(self):
        items = parse_food_items("киндер буэно один батончик")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].pieces, 1)
        foods = local_search(items[0].query)
        self.assertEqual(foods[0].name, "Kinder Bueno")
        self.assertEqual(resolve_grams(items[0], foods[0]), 43)

    def test_bare_number_is_grams(self):
        items = parse_food_items("гречка 80")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].grams, 80)
        self.assertTrue(items[0].explicit_amount)

    def test_dry_vs_boiled(self):
        dry = parse_food_items("гречка сухая 80 г")[0]
        self.assertEqual(dry.query, "гречка сухая")
        self.assertEqual(dry.grams, 80)
        self.assertEqual(local_search(dry.query)[0].name, "Гречка, сухая")
        boiled = parse_food_items("гречка варёная 180 г")[0]
        self.assertEqual(local_search(boiled.query)[0].name, "Гречка, варёная")

    def test_glass_of_juice(self):
        items = parse_food_items("стакан сока")
        self.assertEqual(items[0].grams, 200)
        self.assertEqual(items[0].query, "сока")

    def test_plate_of_soup_strips_verb(self):
        items = parse_food_items("съел тарелку борща")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].query, "борща")
        self.assertEqual(items[0].portion_word, "тарелка")
        self.assertFalse(items[0].explicit_amount)
        self.assertTrue(is_mixed_dish(items[0].query))

    def test_percent_not_parsed_as_grams(self):
        items = parse_food_items("творог 5%")
        self.assertIsNone(items[0].grams)
        self.assertEqual(items[0].query, "творог 5%")

    def test_half_bar(self):
        items = parse_food_items("половина батончика сникерс")
        self.assertEqual(items[0].pieces, 0.5)
        foods = local_search(items[0].query)
        self.assertEqual(foods[0].name, "Snickers")
        self.assertEqual(resolve_grams(items[0], foods[0]), 25)

    def test_two_pieces_of_pizza(self):
        items = parse_food_items("2 куска пиццы")
        self.assertEqual(items[0].grams, 200)

    def test_coffee_with_milk_and_sugar_not_split(self):
        items = parse_food_items("кофе с молоком и сахаром")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].query, "кофе с молоком и сахаром")

    def test_eggs_grams(self):
        items = parse_food_items("2 яйца")
        foods = local_search(items[0].query)
        self.assertEqual(resolve_grams(items[0], foods[0]), 120)

    def test_decimal_comma_not_split(self):
        items = parse_food_items("банан 1,5 кг")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].grams, 1500)

    def test_default_grams(self):
        item = FoodItem(query="банан")
        food = local_search("банан")[0]
        self.assertEqual(resolve_grams(item, food), 100)


class SearchTests(unittest.TestCase):
    def test_latin_and_transliteration(self):
        self.assertEqual(local_search("kinder bueno")[0].name, "Kinder Bueno")
        self.assertEqual(local_search("bueno")[0].name, "Kinder Bueno")
        self.assertEqual(local_search("snickers")[0].name, "Snickers")
        self.assertEqual(local_search("сникерс")[0].name, "Snickers")
        self.assertEqual(local_search("киндер буэно")[0].name, "Kinder Bueno")

    def test_typos(self):
        self.assertEqual(local_search("никерс")[0].name, "Snickers")
        self.assertEqual(local_search("буно")[0].name, "Kinder Bueno")
        self.assertEqual(local_search("киндр")[0].name, "Kinder Bueno")
        self.assertEqual(local_search("snickrs")[0].name, "Snickers")

    def test_fuzzy_best_approximate(self):
        food = fuzzy_best("сникер")
        self.assertIsNotNone(food)
        self.assertEqual(food.name, "Snickers")
        self.assertIsNone(fuzzy_best("кот"))
        self.assertIsNone(fuzzy_best("xyzabc"))

    def test_scored_exact(self):
        scored = local_search_scored("банан")
        self.assertGreaterEqual(scored[0][0], 100)


class MixedDishTests(unittest.TestCase):
    def test_mixed_dishes(self):
        for query in ("борщ", "суп", "суп грибной", "салат оливье", "борща"):
            self.assertTrue(is_mixed_dish(query), query)

    def test_not_mixed(self):
        for query in ("банан", "гречка", "пицца", "творог 5%"):
            self.assertFalse(is_mixed_dish(query), query)


class CorrectionTests(unittest.TestCase):
    def test_parse_correction(self):
        self.assertEqual(parse_correction("не 100, а 130 грамм"), 130)
        self.assertEqual(parse_correction("не 100 грамм, а 130"), 130)
        self.assertEqual(parse_correction("не 0,5 кг, а 700 г"), 700)
        self.assertIsNone(parse_correction("банан 100 г"))


class StorageFeatureTests(unittest.TestCase):
    def test_remember_and_recall(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(str(Path(directory) / "test.sqlite3"), "Asia/Novosibirsk")
            food = {"name": "Kinder Bueno", "kcal": 563, "protein": 8.5, "fat": 35.4, "carbs": 49.4}
            store.remember_food(1, "буэно", food)
            recalled = store.recall_food(1, "буэно")
            self.assertEqual(recalled["name"], "Kinder Bueno")
            self.assertIsNone(store.recall_food(1, "банан"))
            self.assertIsNone(store.recall_food(2, "буэно"))

    def test_update_last_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(str(Path(directory) / "test.sqlite3"), "Asia/Novosibirsk")
            store.add_entry(1, "Гречка, варёная", 100, (110, 4, 1, 20))
            updated = store.update_last_entry(1, 130, (143, 5.2, 1.3, 26))
            self.assertEqual(updated.grams, 130)
            entries, totals = store.today(1)
            self.assertEqual(totals[0], 143)
            self.assertIsNone(store.update_last_entry(2, 100, (0, 0, 0, 0)))

    def test_breakfast_save_and_load(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(str(Path(directory) / "test.sqlite3"), "Asia/Novosibirsk")
            store.add_entry(1, "Овсянка, варёная", 200, (142, 5, 2, 24))
            store.add_entry(1, "Банан", 120, (107, 1.3, 0.4, 27.4))
            entries, _ = store.today(1)
            store.save_breakfast(1, entries)
            saved = store.get_breakfast(1)
            self.assertEqual(len(saved), 2)
            self.assertEqual(saved[0].name, "Овсянка, варёная")
            store.clear_breakfast(1)
            self.assertEqual(store.get_breakfast(1), [])

    def test_frequent_foods(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(str(Path(directory) / "test.sqlite3"), "Asia/Novosibirsk")
            store.add_entry(1, "Банан", 100, (89, 1.1, 0.3, 22.8))
            store.add_entry(1, "Банан", 100, (89, 1.1, 0.3, 22.8))
            store.add_entry(1, "Яблоко", 100, (52, 0.3, 0.2, 13.8))
            rows = store.frequent_foods(1)
            self.assertEqual(rows[0], ("Банан", 2))
            self.assertEqual(rows[1], ("Яблоко", 1))


class WaterTests(unittest.TestCase):
    def test_add_set_and_clamp(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(str(Path(directory) / "test.sqlite3"), "Asia/Novosibirsk")
            self.assertEqual(store.get_water(1, "2026-12-18"), 0)
            self.assertEqual(store.add_water(1, "2026-12-18"), 1)
            self.assertEqual(store.add_water(1, "2026-12-18", 2), 3)
            self.assertEqual(store.get_water(1, "2026-12-18"), 3)
            self.assertEqual(store.add_water(1, "2026-12-18", -10), 0)  # clamped at zero
            self.assertEqual(store.set_water(1, "2026-12-18", 5), 5)
            self.assertEqual(store.get_water(1, "2026-12-18"), 5)

    def test_users_and_days_are_isolated(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(str(Path(directory) / "test.sqlite3"), "Asia/Novosibirsk")
            store.add_water(1, "2026-12-18", 3)
            store.add_water(1, "2026-12-17", 2)
            self.assertEqual(store.get_water(2, "2026-12-18"), 0)
            self.assertEqual(store.water_range(1, "2026-12-17"), {"2026-12-17": 2, "2026-12-18": 3})
            self.assertEqual(store.water_range(1, "2026-12-18"), {"2026-12-18": 3})


class EntryManagementTests(unittest.TestCase):
    def test_delete_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(str(Path(directory) / "test.sqlite3"), "Asia/Novosibirsk")
            first = store.add_entry(1, "Банан", 100, (89, 1, 0, 23))
            second = store.add_entry(1, "Яблоко", 100, (52, 0, 0, 14))
            deleted = store.delete_entry(1, first.id)
            self.assertEqual(deleted.name, "Банан")
            entries, totals = store.today(1)
            self.assertEqual([entry.name for entry in entries], ["Яблоко"])
            self.assertEqual(totals[0], 52)
            # Wrong id / wrong user / already deleted
            self.assertIsNone(store.delete_entry(1, first.id))
            self.assertIsNone(store.delete_entry(1, 99999))
            self.assertIsNone(store.delete_entry(2, second.id))
            entries, _ = store.today(1)
            self.assertEqual(len(entries), 1)

    def test_entries_for_date(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(str(Path(directory) / "test.sqlite3"), "Asia/Novosibirsk")
            store.add_entry(1, "Банан", 100, (89, 1, 0, 23))
            today = store.local_date(1)
            self.assertEqual(len(store.entries_for_date(1, today)), 1)
            self.assertEqual(store.entries_for_date(1, "1999-01-01"), [])


class StatsStorageTests(unittest.TestCase):
    def _insert(self, store, user_id, day, kcal=100.0):
        with store._connect() as db:
            db.execute(
                "INSERT INTO food_logs(user_id,local_date,name,grams,kcal,protein,fat,carbs,logged_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (user_id, day, "Тест", 100, kcal, 1, 1, 1, f"{day}T12:00:00+00:00"),
            )

    def test_daily_totals(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(str(Path(directory) / "test.sqlite3"), "Asia/Novosibirsk")
            self._insert(store, 1, "2026-12-16", 100)
            self._insert(store, 1, "2026-12-16", 150)
            self._insert(store, 1, "2026-12-17", 300)
            self._insert(store, 2, "2026-12-17", 999)
            totals = store.daily_totals(1, "2026-12-16")
            self.assertEqual(totals, {"2026-12-16": (250.0, 2), "2026-12-17": (300.0, 1)})
            self.assertEqual(store.daily_totals(1, "2026-12-17"), {"2026-12-17": (300.0, 1)})

    def _days_ago(self, store, user_id, offset):
        from datetime import date, timedelta

        today = date.fromisoformat(store.local_date(user_id))
        return (today - timedelta(days=offset)).isoformat()

    def test_streak_today_only(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(str(Path(directory) / "test.sqlite3"), "Asia/Novosibirsk")
            store.ensure_user(1)
            self.assertEqual(store.streak_days(1), 0)
            self._insert(store, 1, self._days_ago(store, 1, 0))
            self.assertEqual(store.streak_days(1), 1)

    def test_streak_consecutive_with_gap(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(str(Path(directory) / "test.sqlite3"), "Asia/Novosibirsk")
            store.ensure_user(1)
            for offset in (0, 1, 2, 4, 5):  # gap at day 3 breaks the streak
                self._insert(store, 1, self._days_ago(store, 1, offset))
            self.assertEqual(store.streak_days(1), 3)

    def test_streak_survives_until_day_ends(self):
        # Today is empty but yesterday and the day before have entries -> streak counts from yesterday.
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(str(Path(directory) / "test.sqlite3"), "Asia/Novosibirsk")
            store.ensure_user(1)
            for offset in (1, 2):
                self._insert(store, 1, self._days_ago(store, 1, offset))
            self.assertEqual(store.streak_days(1), 2)

    def test_streak_broken_when_yesterday_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(str(Path(directory) / "test.sqlite3"), "Asia/Novosibirsk")
            store.ensure_user(1)
            self._insert(store, 1, self._days_ago(store, 1, 3))
            self.assertEqual(store.streak_days(1), 0)

    def test_export_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(str(Path(directory) / "test.sqlite3"), "Asia/Novosibirsk")
            store.add_entry(1, "Банан", 100, (89, 1, 0, 23))
            store.add_entry(1, "Яблоко", 150, (78, 0, 0, 21))
            store.add_entry(2, "Груша", 100, (57, 0, 0, 15))
            rows = store.export_rows(1)
            self.assertEqual(len(rows), 2)
            self.assertEqual([row[1] for row in rows], ["Банан", "Яблоко"])
            local_date, name, grams, kcal, protein, fat, carbs, logged_at = rows[0]
            self.assertEqual(name, "Банан")
            self.assertEqual(grams, 100)
            self.assertEqual(kcal, 89)
            self.assertTrue(local_date)
            self.assertTrue(logged_at)


if __name__ == "__main__":
    unittest.main()

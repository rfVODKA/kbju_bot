import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from bot.achievements import ALL, all_earned, evaluate, newly_unlocked, progress_line
from bot.card import render_day_card
from bot.nutrition import detect_meal, parse_food_items
from bot.storage import Storage, auto_meal


class MealParseTests(unittest.TestCase):
    def test_detect_prefix(self):
        self.assertEqual(detect_meal("обед: гречка"), ("обед", "гречка"))
        self.assertEqual(detect_meal("завтрак - овсянка"), ("завтрак", "овсянка"))
        self.assertEqual(detect_meal("на ужин борщ"), ("ужин", "борщ"))
        self.assertEqual(detect_meal("полдник: яблоко"), ("перекус", "яблоко"))

    def test_detect_absent(self):
        self.assertEqual(detect_meal("банан 100 г"), (None, "банан 100 г"))

    def test_parse_items_carries_meal(self):
        items = parse_food_items("ужин: 2 яйца, хлеб")
        self.assertEqual(len(items), 2)
        self.assertTrue(all(item.meal == "ужин" for item in items))

    def test_parse_items_without_meal(self):
        items = parse_food_items("банан")
        self.assertIsNone(items[0].meal)


class StorageMealTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Storage(str(Path(self._tmp.name) / "t.sqlite3"), "UTC")

    def tearDown(self):
        self._tmp.cleanup()

    def test_explicit_meal_kept(self):
        entry = self.store.add_entry(1, "Банан", 100, (89, 1, 0, 23), meal="обед")
        self.assertEqual(entry.meal, "обед")
        stored = self.store.entries_for_date(1, self.store.local_date(1))
        self.assertEqual(stored[0].meal, "обед")

    def test_auto_meal_from_time(self):
        from datetime import time as dtime

        self.assertEqual(auto_meal(datetime(2026, 1, 1, 8, 0)), "завтрак")
        self.assertEqual(auto_meal(datetime(2026, 1, 1, 13, 0)), "обед")
        self.assertEqual(auto_meal(datetime(2026, 1, 1, 18, 30)), "ужин")
        self.assertEqual(auto_meal(datetime(2026, 1, 1, 23, 0)), "перекус")
        self.assertEqual(auto_meal(datetime(2026, 1, 1, 2, 0)), "перекус")
        self.assertEqual(auto_meal(datetime(2026, 1, 1, 4, 0)), "завтрак")
        del dtime

    def test_auto_meal_on_insert(self):
        entry = self.store.add_entry(1, "Банан", 100, (89, 1, 0, 23))
        self.assertIn(entry.meal, {"завтрак", "обед", "ужин", "перекус"})

    def test_update_entry_keeps_meal(self):
        entry = self.store.add_entry(1, "Банан", 100, (89, 1, 0, 23), meal="ужин")
        updated = self.store.update_entry(1, entry.id, 150, (133.5, 1.5, 0, 34.5))
        self.assertEqual(updated.meal, "ужин")
        self.assertEqual(updated.grams, 150)


class WeightStorageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Storage(str(Path(self._tmp.name) / "t.sqlite3"), "UTC")

    def tearDown(self):
        self._tmp.cleanup()

    def test_set_and_read(self):
        self.assertIsNone(self.store.latest_weight(1))
        day = self.store.set_weight(1, 75.5)
        self.assertEqual(self.store.latest_weight(1), (75.5, day))
        self.assertEqual(self.store.weight_count(1), 1)

    def test_upsert_same_day(self):
        self.store.set_weight(1, 75.5)
        self.store.set_weight(1, 75.3)
        self.assertEqual(self.store.latest_weight(1)[0], 75.3)
        self.assertEqual(self.store.weight_count(1), 1)

    def test_weight_range(self):
        self.store.set_weight(1, 75.5)
        with self.store._connect() as db:
            db.execute(
                "INSERT INTO weight_logs(user_id,local_date,weight,logged_at) VALUES(?,?,?,?)",
                (1, "2026-12-13", 75.8, "2026-12-13T08:00:00+00:00"),
            )
        rng = self.store.weight_range(1, "2026-12-01")
        self.assertEqual(rng["2026-12-13"], 75.8)
        self.assertEqual(len(rng), 2)


class RecipeStorageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Storage(str(Path(self._tmp.name) / "t.sqlite3"), "UTC")

    def tearDown(self):
        self._tmp.cleanup()

    def test_crud(self):
        items = [("Банан", 100.0, 89.0, 1.1, 0.3, 22.8), ("Молоко 2.5%", 200.0, 124.0, 6.4, 6.8, 9.8)]
        self.store.save_recipe(1, "мой борщ", 2, (213.0, 7.5, 7.1, 32.6), items)
        recipe = self.store.get_recipe(1, "мой борщ")
        self.assertEqual(recipe["portions"], 2)
        self.assertEqual(len(self.store.recipe_items(1, "мой борщ")), 2)
        self.assertEqual([r["name"] for r in self.store.list_recipes(1)], ["мой борщ"])
        # overwrite
        self.store.save_recipe(1, "мой борщ", 3, (213.0, 7.5, 7.1, 32.6), items[:1])
        self.assertEqual(self.store.get_recipe(1, "мой борщ")["portions"], 3)
        self.assertEqual(len(self.store.recipe_items(1, "мой борщ")), 1)
        self.assertTrue(self.store.delete_recipe(1, "мой борщ"))
        self.assertIsNone(self.store.get_recipe(1, "мой борщ"))
        self.assertFalse(self.store.delete_recipe(1, "мой борщ"))


class AchievementStorageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Storage(str(Path(self._tmp.name) / "t.sqlite3"), "UTC")

    def tearDown(self):
        self._tmp.cleanup()

    def test_keys_idempotent(self):
        self.assertEqual(self.store.achievement_keys(1), set())
        self.store.add_achievements(1, ["first_log"])
        self.store.add_achievements(1, ["first_log", "streak7"])
        self.assertEqual(self.store.achievement_keys(1), {"first_log", "streak7"})

    def test_total_entries(self):
        self.assertEqual(self.store.total_entries(1), 0)
        self.store.add_entry(1, "Банан", 100, (89, 1, 0, 23))
        self.assertEqual(self.store.total_entries(1), 1)

    def test_water_days_at_target(self):
        for offset in range(6):
            day = (date.today() - timedelta(days=offset)).isoformat()
            self.store.set_water(1, day, 8)
        self.store.set_water(1, (date.today() - timedelta(days=10)).isoformat(), 8)
        since = (date.today() - timedelta(days=6)).isoformat()
        self.assertEqual(self.store.water_days_at_target(1, 8, since), 6)


class RecentAndImportTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Storage(str(Path(self._tmp.name) / "t.sqlite3"), "UTC")

    def tearDown(self):
        self._tmp.cleanup()

    def test_recent_names_order(self):
        self.store.add_entry(1, "Банан", 100, (89, 1, 0, 23))
        self.store.add_entry(1, "Яблоко", 100, (52, 0, 0, 14))
        self.store.add_entry(1, "Банан", 100, (89, 1, 0, 23))
        self.assertEqual(self.store.recent_names(1, 2), ["Банан", "Яблоко"])

    def test_last_entry_for_name(self):
        self.assertIsNone(self.store.last_entry_for_name(1, "Банан"))
        self.store.add_entry(1, "Банан", 120, (107, 1, 0, 27))
        last = self.store.last_entry_for_name(1, "Банан")
        self.assertEqual(last.grams, 120)

    def test_import_entry(self):
        self.store.import_entry(1, "2026-12-18", "Банан", 100, (89, 1.1, 0.3, 22.8), "2026-12-18T08:30:00+00:00")
        entries = self.store.entries_for_date(1, "2026-12-18")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].meal, "завтрак")


class WaterTargetAndReportTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Storage(str(Path(self._tmp.name) / "t.sqlite3"), "UTC")

    def tearDown(self):
        self._tmp.cleanup()

    def test_water_target_clamped(self):
        self.assertEqual(self.store.get_user(1)["water_target"], 8)
        self.assertEqual(self.store.set_water_target(1, 12), 12)
        self.assertEqual(self.store.set_water_target(1, 100), 30)
        self.assertEqual(self.store.set_water_target(1, 0), 1)

    def test_report_flag(self):
        self.assertEqual(self.store.get_user(1)["weekly_report"], 1)
        self.store.set_report(1, False)
        self.assertEqual(self.store.get_user(1)["weekly_report"], 0)

    def test_weekly_candidates_sunday_evening(self):
        self.store.ensure_user(1)
        # 2026-12-20 is a Sunday; 21:00 UTC is inside the 20-23 window (tz=UTC).
        now = datetime(2026, 12, 20, 21, 0, tzinfo=UTC)
        candidates = self.store.weekly_report_candidates(now)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["user_id"], 1)
        self.assertTrue(candidates[0]["week_key"].startswith("2026-W"))
        # Once marked — not offered again for the same week.
        self.store.mark_weekly_report_sent(1, candidates[0]["week_key"])
        self.assertEqual(self.store.weekly_report_candidates(now), [])

    def test_weekly_candidates_monday_and_optout(self):
        self.store.ensure_user(1)
        monday = datetime(2026, 12, 21, 21, 0, tzinfo=UTC)
        self.assertEqual(self.store.weekly_report_candidates(monday), [])
        sunday = datetime(2026, 12, 20, 21, 0, tzinfo=UTC)
        self.store.set_report(1, False)
        self.assertEqual(self.store.weekly_report_candidates(sunday), [])


class AchievementsLogicTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Storage(str(Path(self._tmp.name) / "t.sqlite3"), "UTC")

    def tearDown(self):
        self._tmp.cleanup()

    def _insert_day(self, day: str, kcal: float = 1800.0):
        with self.store._connect() as db:
            db.execute(
                "INSERT INTO food_logs(user_id,local_date,name,grams,kcal,protein,fat,carbs,logged_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (1, day, "Тест", 100, kcal, 1, 1, 1, f"{day}T12:00:00+00:00"),
            )

    def test_fresh_user_gets_first_log_only_after_logging(self):
        self.assertEqual(evaluate(self.store, 1), [])
        self._insert_day(self.store.local_date(1))
        keys = [a.key for a in evaluate(self.store, 1)]
        self.assertEqual(keys, ["first_log"])

    def test_newly_unlocked_only_once(self):
        self._insert_day(self.store.local_date(1))
        first = newly_unlocked(self.store, 1)
        self.assertEqual([a.key for a in first], ["first_log"])
        self.assertEqual(newly_unlocked(self.store, 1), [])

    def test_streak7(self):
        today = date.fromisoformat(self.store.local_date(1))
        for offset in range(7):
            self._insert_day((today - timedelta(days=offset)).isoformat())
        keys = {a.key for a in evaluate(self.store, 1)}
        self.assertIn("streak7", keys)
        self.assertNotIn("streak30", keys)

    def test_water5(self):
        today = date.fromisoformat(self.store.local_date(1))
        for offset in range(5):
            self.store.set_water(1, (today - timedelta(days=offset)).isoformat(), 8)
        keys = {a.key for a in evaluate(self.store, 1)}
        self.assertIn("water5", keys)

    def test_perfect_day(self):
        self.store.set_targets(1, 2000, 120, 70, 220)
        self._insert_day(self.store.local_date(1), kcal=1950)
        keys = {a.key for a in evaluate(self.store, 1)}
        self.assertIn("perfect_day", keys)

    def test_no_perfect_day_without_target(self):
        self._insert_day(self.store.local_date(1), kcal=2000)
        keys = {a.key for a in evaluate(self.store, 1)}
        self.assertNotIn("perfect_day", keys)

    def test_weigher(self):
        with self.store._connect() as db:
            for offset in range(10):
                day = (date.today() - timedelta(days=offset)).isoformat()
                db.execute(
                    "INSERT INTO weight_logs(user_id,local_date,weight,logged_at) VALUES(?,?,?,?)",
                    (1, day, 75.0, f"{day}T08:00:00+00:00"),
                )
        keys = {a.key for a in evaluate(self.store, 1)}
        self.assertIn("weigher", keys)

    def test_progress_line_and_all_earned(self):
        self.assertEqual(progress_line(self.store, 1), "🏅 Достижения: 0/7")
        self._insert_day(self.store.local_date(1))
        newly_unlocked(self.store, 1)
        self.assertEqual(len(all_earned(self.store, 1)), 1)
        self.assertIn("1/7", progress_line(self.store, 1))

    def test_catalog_size(self):
        self.assertEqual(len(ALL), 7)


class CardTests(unittest.TestCase):
    def test_renders_png(self):
        payload = render_day_card(
            day="2026-12-19",
            totals=(1743.0, 62.0, 48.0, 240.0),
            target=2000,
            entries=[("Овсянка, варёная", 200), ("Банан", 120)],
            water=(3, 8),
            streak=5,
            weight=75.2,
            badges=3,
        )
        self.assertTrue(payload.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(len(payload), 5000)

    def test_renders_without_target_or_entries(self):
        payload = render_day_card(
            day="2026-12-19",
            totals=(0.0, 0.0, 0.0, 0.0),
            target=None,
            entries=[],
            water=(0, 8),
            streak=0,
        )
        self.assertTrue(payload.startswith(b"\x89PNG\r\n\x1a\n"))


if __name__ == "__main__":
    unittest.main()

"""Migration tests: a v1 database (first release schema) must open in the current Storage."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from bot.storage import Storage

V1_SCHEMA = """
CREATE TABLE users (
    user_id INTEGER PRIMARY KEY,
    timezone TEXT NOT NULL,
    reminder_time TEXT,
    reminder_sent_date TEXT,
    target_kcal REAL,
    target_protein REAL,
    target_fat REAL,
    target_carbs REAL
);
CREATE TABLE food_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    local_date TEXT NOT NULL,
    name TEXT NOT NULL,
    grams REAL NOT NULL,
    kcal REAL NOT NULL,
    protein REAL NOT NULL,
    fat REAL NOT NULL,
    carbs REAL NOT NULL,
    logged_at TEXT NOT NULL
);
CREATE TABLE food_aliases (
    user_id INTEGER NOT NULL,
    query_norm TEXT NOT NULL,
    name TEXT NOT NULL,
    kcal REAL NOT NULL,
    protein REAL NOT NULL,
    fat REAL NOT NULL,
    carbs REAL NOT NULL,
    PRIMARY KEY(user_id, query_norm)
);
CREATE TABLE usual_breakfast (
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    grams REAL NOT NULL,
    kcal REAL NOT NULL,
    protein REAL NOT NULL,
    fat REAL NOT NULL,
    carbs REAL NOT NULL
);
CREATE TABLE water_logs (
    user_id INTEGER NOT NULL,
    local_date TEXT NOT NULL,
    glasses INTEGER NOT NULL,
    PRIMARY KEY(user_id, local_date)
);
CREATE TABLE weight_logs (
    user_id INTEGER NOT NULL,
    local_date TEXT NOT NULL,
    weight REAL NOT NULL,
    logged_at TEXT NOT NULL,
    PRIMARY KEY(user_id, local_date)
);
"""


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self._tmp.name) / "old.sqlite3")

    def tearDown(self):
        self._tmp.cleanup()

    def _make_v1_db(self) -> None:
        with sqlite3.connect(self.path) as db:
            db.executescript(V1_SCHEMA)
            db.execute(
                "INSERT INTO users(user_id, timezone, target_kcal) VALUES(1, 'UTC', 2000)"
            )
            db.execute(
                "INSERT INTO food_logs(user_id,local_date,name,grams,kcal,protein,fat,carbs,logged_at)"
                " VALUES(1,'2026-12-17','Овсянка',150,110,4,2,18,'2026-12-17T08:00:00+00:00')"
            )
            db.execute(
                "INSERT INTO food_logs(user_id,local_date,name,grams,kcal,protein,fat,carbs,logged_at)"
                " VALUES(1,'2026-12-17','Паста',200,320,12,6,52,'2026-12-17T13:30:00+00:00')"
            )
            db.execute(
                "INSERT INTO food_logs(user_id,local_date,name,grams,kcal,protein,fat,carbs,logged_at)"
                " VALUES(1,'2026-12-17','Йогурт',120,90,4,3,12,'2026-12-17T23:10:00+00:00')"
            )
            db.execute(
                "INSERT INTO water_logs(user_id,local_date,glasses) VALUES(1,'2026-12-17',5)"
            )
            db.execute(
                "INSERT INTO weight_logs(user_id,local_date,weight,logged_at)"
                " VALUES(1,'2026-12-17',80.4,'2026-12-17T09:00:00+00:00')"
            )

    def test_v1_rows_survive_and_columns_are_added(self):
        self._make_v1_db()
        store = Storage(self.path, "UTC")
        user = store.get_user(1)
        # Old data intact.
        self.assertEqual(user["timezone"], "UTC")
        self.assertEqual(user["target_kcal"], 2000)
        # New columns exist with sane defaults.
        self.assertEqual(user["lang"], "ru")
        self.assertEqual(user["water_target"], 8)
        self.assertEqual(user["weekly_report"], 1)
        self.assertIsNone(user["sex"])
        self.assertIsNone(user["age"])
        self.assertIsNone(user["height"])
        self.assertIsNone(user["water_reminder"])
        # Food rows preserved and meal backfilled from the logged hour.
        entries = store.entries_for_date(1, "2026-12-17")
        self.assertEqual([entry.name for entry in entries], ["Овсянка", "Паста", "Йогурт"])
        self.assertEqual([entry.meal for entry in entries], ["завтрак", "обед", "перекус"])
        # Water/weight rows preserved.
        self.assertEqual(store.get_water(1, "2026-12-17"), 5)
        self.assertEqual(store.latest_weight(1), (80.4, "2026-12-17"))

    def test_migrated_db_supports_new_features(self):
        self._make_v1_db()
        store = Storage(self.path, "UTC")
        # Tables created for old databases.
        self.assertEqual(store.achievement_keys(1), set())
        self.assertEqual(store.list_recipes(1), [])
        # New write APIs work on a migrated database.
        store.set_lang(1, "en")
        self.assertEqual(store.get_user(1)["lang"], "en")
        store.set_water_reminder(1, "13:00")
        self.assertEqual(store.get_user(1)["water_reminder"], "13:00")
        store.set_profile(1, "m", 34, 181.5)
        profile = store.get_user(1)
        self.assertEqual((profile["sex"], profile["age"], profile["height"]), ("m", 34, 181.5))
        # Back-dated entry on the migrated schema.
        entry = store.add_entry(1, "Банан", 100, (89, 1.1, 0.3, 22.8), local_date="2026-12-16")
        self.assertIn(entry.meal, {"завтрак", "обед", "ужин", "перекус"})
        self.assertTrue(store.has_entry(1, "2026-12-16", "Банан", 100))
        # Opening the same file again must be idempotent.
        store2 = Storage(self.path, "UTC")
        self.assertEqual(store2.get_user(1)["lang"], "en")
        self.assertEqual(len(store2.entries_for_date(1, "2026-12-17")), 3)

    def test_v1_empty_database_gets_all_tables(self):
        store = Storage(self.path, "UTC")
        store.ensure_user(7)
        self.assertEqual(store.get_user(7)["lang"], "ru")
        self.assertEqual(store.total_entries(7), 0)


if __name__ == "__main__":
    unittest.main()

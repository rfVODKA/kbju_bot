from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class LogEntry:
    id: int
    name: str
    grams: float
    kcal: float
    protein: float
    fat: float
    carbs: float
    logged_at: str
    meal: str = ""


def auto_meal(moment: datetime) -> str:
    """Guess the meal from local time: breakfast 4-11, lunch 11-16, dinner 16-21, else snack."""
    hour = moment.hour
    if 4 <= hour < 11:
        return "завтрак"
    if 11 <= hour < 16:
        return "обед"
    if 16 <= hour < 21:
        return "ужин"
    return "перекус"


class Storage:
    def __init__(self, database_path: str, default_timezone: str):
        self.database_path = database_path
        self.default_timezone = default_timezone
        Path(database_path).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    timezone TEXT NOT NULL,
                    reminder_time TEXT,
                    reminder_sent_date TEXT,
                    target_kcal REAL,
                    target_protein REAL,
                    target_fat REAL,
                    target_carbs REAL
                );
                CREATE TABLE IF NOT EXISTS food_logs (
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
                CREATE INDEX IF NOT EXISTS idx_food_logs_user_date ON food_logs(user_id, local_date, id);
                CREATE TABLE IF NOT EXISTS food_aliases (
                    user_id INTEGER NOT NULL,
                    query_norm TEXT NOT NULL,
                    name TEXT NOT NULL,
                    kcal REAL NOT NULL,
                    protein REAL NOT NULL,
                    fat REAL NOT NULL,
                    carbs REAL NOT NULL,
                    PRIMARY KEY(user_id, query_norm)
                );
                CREATE TABLE IF NOT EXISTS usual_breakfast (
                    user_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    grams REAL NOT NULL,
                    kcal REAL NOT NULL,
                    protein REAL NOT NULL,
                    fat REAL NOT NULL,
                    carbs REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS water_logs (
                    user_id INTEGER NOT NULL,
                    local_date TEXT NOT NULL,
                    glasses INTEGER NOT NULL,
                    PRIMARY KEY(user_id, local_date)
                );
                CREATE TABLE IF NOT EXISTS weight_logs (
                    user_id INTEGER NOT NULL,
                    local_date TEXT NOT NULL,
                    weight REAL NOT NULL,
                    logged_at TEXT NOT NULL,
                    PRIMARY KEY(user_id, local_date)
                );
                CREATE TABLE IF NOT EXISTS achievements (
                    user_id INTEGER NOT NULL,
                    key TEXT NOT NULL,
                    unlocked_at TEXT NOT NULL,
                    PRIMARY KEY(user_id, key)
                );
                CREATE TABLE IF NOT EXISTS recipes (
                    user_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    portions INTEGER NOT NULL,
                    total_kcal REAL NOT NULL,
                    total_protein REAL NOT NULL,
                    total_fat REAL NOT NULL,
                    total_carbs REAL NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(user_id, name)
                );
                CREATE TABLE IF NOT EXISTS recipe_items (
                    user_id INTEGER NOT NULL,
                    recipe_name TEXT NOT NULL,
                    pos INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    grams REAL NOT NULL,
                    kcal REAL NOT NULL,
                    protein REAL NOT NULL,
                    fat REAL NOT NULL,
                    carbs REAL NOT NULL,
                    PRIMARY KEY(user_id, recipe_name, pos)
                );
                CREATE TABLE IF NOT EXISTS custom_foods (
                    user_id INTEGER NOT NULL,
                    query_norm TEXT NOT NULL,
                    name TEXT NOT NULL,
                    kcal REAL NOT NULL,
                    protein REAL NOT NULL,
                    fat REAL NOT NULL,
                    carbs REAL NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(user_id, query_norm)
                );
                """
            )
            self._migrate(db)

    def _migrate(self, db: sqlite3.Connection) -> None:
        """Add columns introduced after the first release (works for old and fresh DBs)."""
        wanted = {
            "users": {
                "water_target": "INTEGER DEFAULT 8",
                "weekly_report": "INTEGER DEFAULT 1",
                "weekly_report_sent": "TEXT",
                "sex": "TEXT",
                "age": "INTEGER",
                "height": "REAL",
                "lang": "TEXT NOT NULL DEFAULT 'ru'",
                "water_reminder": "TEXT",
                "water_reminder_sent_date": "TEXT",
                "water_reminder2": "TEXT",
                "target_weight": "REAL",
                "target_weight_date": "TEXT",
                "auto_backup": "INTEGER DEFAULT 0",
                "auto_backup_sent": "TEXT",
            },
            "food_logs": {"meal": "TEXT NOT NULL DEFAULT ''"},
        }
        for table, columns in wanted.items():
            existing = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
            for name, declaration in columns.items():
                if name not in existing:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")
        # Backfill meal for old rows from the logged hour (UTC approximation).
        db.execute(
            """
            UPDATE food_logs SET meal = CASE
                WHEN CAST(substr(logged_at,12,2) AS INTEGER) >= 4
                     AND CAST(substr(logged_at,12,2) AS INTEGER) < 11 THEN 'завтрак'
                WHEN CAST(substr(logged_at,12,2) AS INTEGER) >= 11
                     AND CAST(substr(logged_at,12,2) AS INTEGER) < 16 THEN 'обед'
                WHEN CAST(substr(logged_at,12,2) AS INTEGER) >= 16
                     AND CAST(substr(logged_at,12,2) AS INTEGER) < 21 THEN 'ужин'
                ELSE 'перекус'
            END
            WHERE meal = ''
            """
        )

    # ------------------------------------------------------------- users

    def ensure_user(self, user_id: int) -> None:
        with self._connect() as db:
            db.execute("INSERT OR IGNORE INTO users(user_id, timezone) VALUES(?, ?)", (user_id, self.default_timezone))

    def get_user(self, user_id: int) -> dict:
        self.ensure_user(user_id)
        with self._connect() as db:
            row = db.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
            return dict(row)

    def set_timezone(self, user_id: int, timezone_name: str) -> None:
        ZoneInfo(timezone_name)  # validate before writing
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute("UPDATE users SET timezone=?, reminder_sent_date=NULL WHERE user_id=?", (timezone_name, user_id))

    def set_reminder(self, user_id: int, reminder_time: str | None) -> None:
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute("UPDATE users SET reminder_time=?, reminder_sent_date=NULL WHERE user_id=?", (reminder_time, user_id))

    def set_targets(self, user_id: int, kcal: float, protein: float, fat: float, carbs: float) -> None:
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute(
                "UPDATE users SET target_kcal=?, target_protein=?, target_fat=?, target_carbs=? WHERE user_id=?",
                (kcal, protein, fat, carbs, user_id),
            )

    def set_water_target(self, user_id: int, value: int) -> int:
        target = min(30, max(1, int(value)))
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute("UPDATE users SET water_target=? WHERE user_id=?", (target, user_id))
        return target

    def set_report(self, user_id: int, enabled: bool) -> None:
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute("UPDATE users SET weekly_report=? WHERE user_id=?", (1 if enabled else 0, user_id))

    def set_lang(self, user_id: int, lang: str) -> None:
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute("UPDATE users SET lang=? WHERE user_id=?", (lang, user_id))

    def set_profile(self, user_id: int, sex: str, age: int, height: float) -> None:
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute("UPDATE users SET sex=?, age=?, height=? WHERE user_id=?", (sex, age, height, user_id))

    def set_water_reminder(
        self, user_id: int, reminder_time: str | None, reminder_time2: str | None = None
    ) -> None:
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute(
                "UPDATE users SET water_reminder=?, water_reminder2=?, water_reminder_sent_date=NULL "
                "WHERE user_id=?",
                (reminder_time, reminder_time2, user_id),
            )

    def set_goal_weight(self, user_id: int, weight: float | None, when: str | None = None) -> None:
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute(
                "UPDATE users SET target_weight=?, target_weight_date=? WHERE user_id=?",
                (weight, when, user_id),
            )

    def set_auto_backup(self, user_id: int, enabled: bool) -> None:
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute(
                "UPDATE users SET auto_backup=?, auto_backup_sent=NULL WHERE user_id=?",
                (1 if enabled else 0, user_id),
            )

    # -------------------------------------------------------- food logs

    def local_date(self, user_id: int) -> str:
        user = self.get_user(user_id)
        return datetime.now(ZoneInfo(user["timezone"])).date().isoformat()

    def add_entry(
        self,
        user_id: int,
        name: str,
        grams: float,
        nutrients: tuple[float, float, float, float],
        meal: str | None = None,
        local_date: str | None = None,
    ) -> LogEntry:
        """Log a product; `local_date` back-dates the entry (time of day is kept)."""
        user = self.get_user(user_id)
        now = datetime.now(UTC)
        local = now.astimezone(ZoneInfo(user["timezone"]))
        if local_date is not None:
            local = datetime.combine(date.fromisoformat(local_date), local.time(), tzinfo=local.tzinfo)
        resolved_date = local.date().isoformat()
        resolved_meal = meal or auto_meal(local)
        logged_at = local.astimezone(UTC).isoformat()
        with self._connect() as db:
            cursor = db.execute(
                "INSERT INTO food_logs(user_id,local_date,name,grams,kcal,protein,fat,carbs,logged_at,meal) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (user_id, resolved_date, name, grams, *nutrients, logged_at, resolved_meal),
            )
            entry_id = cursor.lastrowid
        return LogEntry(entry_id, name, grams, *nutrients, logged_at, resolved_meal)

    def has_entry(self, user_id: int, local_date: str, name: str, grams: float) -> bool:
        with self._connect() as db:
            row = db.execute(
                "SELECT 1 FROM food_logs WHERE user_id=? AND local_date=? AND name=? AND grams=? LIMIT 1",
                (user_id, local_date, name, grams),
            ).fetchone()
        return row is not None

    def entries_for_date(self, user_id: int, day: str) -> list[LogEntry]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT id,name,grams,kcal,protein,fat,carbs,logged_at,meal FROM food_logs WHERE user_id=? AND local_date=? ORDER BY id",
                (user_id, day),
            ).fetchall()
        return [
            LogEntry(row["id"], row["name"], row["grams"], row["kcal"], row["protein"], row["fat"], row["carbs"], row["logged_at"], row["meal"])
            for row in rows
        ]

    def today(self, user_id: int) -> tuple[list[LogEntry], tuple[float, float, float, float]]:
        entries = self.entries_for_date(user_id, self.local_date(user_id))
        totals = tuple(round(sum(getattr(entry, field) for entry in entries), 1) for field in ("kcal", "protein", "fat", "carbs"))
        return entries, totals

    def undo_today(self, user_id: int) -> LogEntry | None:
        entries, _ = self.today(user_id)
        if not entries:
            return None
        entry = entries[-1]
        with self._connect() as db:
            db.execute("DELETE FROM food_logs WHERE id=? AND user_id=?", (entry.id, user_id))
        return entry

    def delete_entry(self, user_id: int, entry_id: int) -> LogEntry | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT id,name,grams,kcal,protein,fat,carbs,logged_at,meal FROM food_logs WHERE id=? AND user_id=?",
                (entry_id, user_id),
            ).fetchone()
            if row is None:
                return None
            db.execute("DELETE FROM food_logs WHERE id=? AND user_id=?", (entry_id, user_id))
        return LogEntry(row["id"], row["name"], row["grams"], row["kcal"], row["protein"], row["fat"], row["carbs"], row["logged_at"], row["meal"])

    def update_entry(
        self,
        user_id: int,
        entry_id: int,
        grams: float,
        nutrients: tuple[float, float, float, float],
    ) -> LogEntry | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT id,name,logged_at,meal FROM food_logs WHERE id=? AND user_id=?",
                (entry_id, user_id),
            ).fetchone()
            if row is None:
                return None
            db.execute(
                "UPDATE food_logs SET grams=?, kcal=?, protein=?, fat=?, carbs=? WHERE id=? AND user_id=?",
                (grams, *nutrients, entry_id, user_id),
            )
        return LogEntry(row["id"], row["name"], grams, *nutrients, row["logged_at"], row["meal"])

    def update_last_entry(self, user_id: int, grams: float, nutrients: tuple[float, float, float, float]) -> LogEntry | None:
        entries, _ = self.today(user_id)
        if not entries:
            return None
        return self.update_entry(user_id, entries[-1].id, grams, nutrients)

    def move_entry(self, user_id: int, entry_id: int, new_local_date: str) -> LogEntry | None:
        """Move an entry to another date, keeping its local time of day (and recomputing the meal)."""
        with self._connect() as db:
            row = db.execute(
                "SELECT id,name,grams,kcal,protein,fat,carbs,logged_at,meal FROM food_logs WHERE id=? AND user_id=?",
                (entry_id, user_id),
            ).fetchone()
            if row is None:
                return None
            user = self.get_user(user_id)
            local = datetime.fromisoformat(row["logged_at"]).astimezone(ZoneInfo(user["timezone"]))
            new_local = datetime.combine(date.fromisoformat(new_local_date), local.time(), tzinfo=local.tzinfo)
            new_logged_at = new_local.astimezone(UTC).isoformat()
            meal = auto_meal(new_local)
            db.execute(
                "UPDATE food_logs SET local_date=?, logged_at=?, meal=? WHERE id=? AND user_id=?",
                (new_local_date, new_logged_at, meal, entry_id, user_id),
            )
        return LogEntry(row["id"], row["name"], row["grams"], row["kcal"], row["protein"], row["fat"], row["carbs"], new_logged_at, meal)

    def last_entry_for_name(self, user_id: int, name: str) -> LogEntry | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT id,name,grams,kcal,protein,fat,carbs,logged_at,meal FROM food_logs WHERE user_id=? AND name=? ORDER BY id DESC LIMIT 1",
                (user_id, name),
            ).fetchone()
        if row is None:
            return None
        return LogEntry(row["id"], row["name"], row["grams"], row["kcal"], row["protein"], row["fat"], row["carbs"], row["logged_at"], row["meal"])

    def recent_names(self, user_id: int, limit: int = 3) -> list[str]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT name FROM food_logs WHERE user_id=? GROUP BY name ORDER BY MAX(id) DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [row["name"] for row in rows]

    def import_entry(
        self,
        user_id: int,
        local_date: str,
        name: str,
        grams: float,
        nutrients: tuple[float, float, float, float],
        logged_at: str,
        meal: str | None = None,
    ) -> None:
        if meal is None:
            try:
                meal = auto_meal(datetime.fromisoformat(logged_at))
            except ValueError:
                meal = "перекус"
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute(
                "INSERT INTO food_logs(user_id,local_date,name,grams,kcal,protein,fat,carbs,logged_at,meal) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (user_id, local_date, name, grams, *nutrients, logged_at, meal),
            )

    def total_entries(self, user_id: int) -> int:
        with self._connect() as db:
            row = db.execute("SELECT COUNT(*) AS c FROM food_logs WHERE user_id=?", (user_id,)).fetchone()
        return row["c"]

    def daily_totals(self, user_id: int, since_day: str) -> dict[str, tuple[float, int]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT local_date, SUM(kcal) AS kcal, COUNT(*) AS c FROM food_logs "
                "WHERE user_id=? AND local_date>=? GROUP BY local_date ORDER BY local_date",
                (user_id, since_day),
            ).fetchall()
        return {row["local_date"]: (round(row["kcal"], 1), row["c"]) for row in rows}

    def meal_totals(self, user_id: int, since_day: str) -> dict[str, tuple[float, int]]:
        """Per meal over [since_day, today]: (total kcal, days with that meal)."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT meal, SUM(kcal) AS kcal, COUNT(DISTINCT local_date) AS days FROM food_logs "
                "WHERE user_id=? AND local_date>=? GROUP BY meal",
                (user_id, since_day),
            ).fetchall()
        return {row["meal"] or "перекус": (round(row["kcal"], 1), row["days"]) for row in rows}

    def macros_since(self, user_id: int, since_day: str) -> tuple[float, float, float, float]:
        """Window totals: (kcal, protein, fat, carbs)."""
        with self._connect() as db:
            row = db.execute(
                "SELECT COALESCE(SUM(kcal),0) AS kcal, COALESCE(SUM(protein),0) AS p, "
                "COALESCE(SUM(fat),0) AS f, COALESCE(SUM(carbs),0) AS c FROM food_logs "
                "WHERE user_id=? AND local_date>=?",
                (user_id, since_day),
            ).fetchone()
        return (round(row["kcal"], 1), round(row["p"], 1), round(row["f"], 1), round(row["c"], 1))

    def streak_days(self, user_id: int) -> int:
        """Consecutive days with at least one entry, counting back from today (or yesterday if today is empty)."""
        today = self.local_date(user_id)
        with self._connect() as db:
            rows = db.execute(
                "SELECT DISTINCT local_date FROM food_logs WHERE user_id=? ORDER BY local_date DESC LIMIT 400",
                (user_id,),
            ).fetchall()
        dates = {row["local_date"] for row in rows}
        cursor = date.fromisoformat(today)
        if today not in dates:
            cursor -= timedelta(days=1)
        streak = 0
        while cursor.isoformat() in dates:
            streak += 1
            cursor -= timedelta(days=1)
        return streak

    def export_rows(self, user_id: int) -> list[tuple[str, str, float, float, float, float, float, str]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT local_date,name,grams,kcal,protein,fat,carbs,logged_at FROM food_logs WHERE user_id=? ORDER BY local_date,id",
                (user_id,),
            ).fetchall()
        return [tuple(row) for row in rows]

    # ------------------------------------------------------ preferences

    def remember_food(self, user_id: int, query_norm: str, food: dict) -> None:
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute(
                "INSERT INTO food_aliases(user_id,query_norm,name,kcal,protein,fat,carbs) VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(user_id,query_norm) DO UPDATE SET name=excluded.name,kcal=excluded.kcal,"
                "protein=excluded.protein,fat=excluded.fat,carbs=excluded.carbs",
                (user_id, query_norm, food["name"], food["kcal"], food["protein"], food["fat"], food["carbs"]),
            )

    def recall_food(self, user_id: int, query_norm: str) -> dict | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT name,kcal,protein,fat,carbs FROM food_aliases WHERE user_id=? AND query_norm=?",
                (user_id, query_norm),
            ).fetchone()
        return dict(row) if row else None

    def save_breakfast(self, user_id: int, entries: list[LogEntry]) -> None:
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute("DELETE FROM usual_breakfast WHERE user_id=?", (user_id,))
            db.executemany(
                "INSERT INTO usual_breakfast(user_id,name,grams,kcal,protein,fat,carbs) VALUES(?,?,?,?,?,?,?)",
                [(user_id, entry.name, entry.grams, entry.kcal, entry.protein, entry.fat, entry.carbs) for entry in entries],
            )

    def get_breakfast(self, user_id: int) -> list[LogEntry]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT name,grams,kcal,protein,fat,carbs FROM usual_breakfast WHERE user_id=? ORDER BY rowid",
                (user_id,),
            ).fetchall()
        return [LogEntry(0, row["name"], row["grams"], row["kcal"], row["protein"], row["fat"], row["carbs"], "") for row in rows]

    def clear_breakfast(self, user_id: int) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM usual_breakfast WHERE user_id=?", (user_id,))

    def frequent_foods(self, user_id: int, limit: int = 10) -> list[tuple[str, int]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT name, COUNT(*) AS c FROM food_logs WHERE user_id=? GROUP BY name ORDER BY c DESC, name LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [(row["name"], row["c"]) for row in rows]

    # ------------------------------------------------------ custom foods

    @staticmethod
    def _norm(text: str) -> str:
        import re
        import unicodedata

        text = text.lower().replace("ё", "е")
        text = unicodedata.normalize("NFKC", text)
        return re.sub(r"[^\w%]+", " ", text).strip()

    def save_custom_food(
        self, user_id: int, name: str, nutrients: tuple[float, float, float, float]
    ) -> None:
        """User-declared food with per-100 g macros; searched before the catalog."""
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute(
                "INSERT INTO custom_foods(user_id,query_norm,name,kcal,protein,fat,carbs,created_at) "
                "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(user_id,query_norm) DO UPDATE SET "
                "name=excluded.name,kcal=excluded.kcal,protein=excluded.protein,"
                "fat=excluded.fat,carbs=excluded.carbs",
                (user_id, self._norm(name), name, *nutrients, datetime.now(UTC).isoformat()),
            )

    def list_custom_foods(self, user_id: int) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT name,kcal,protein,fat,carbs FROM custom_foods WHERE user_id=? ORDER BY name",
                (user_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def find_custom_food(self, user_id: int, query: str) -> dict | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT name,kcal,protein,fat,carbs FROM custom_foods WHERE user_id=? AND query_norm=?",
                (user_id, self._norm(query)),
            ).fetchone()
        return dict(row) if row else None

    def custom_food_matches(self, user_id: int, query: str) -> list[dict]:
        """Partial matches: the query contains the food name or vice versa."""
        needle = self._norm(query)
        if not needle:
            return []
        foods = self.list_custom_foods(user_id)
        return [
            food
            for food in foods
            if (n := self._norm(food["name"])) and (n in needle or needle in n)
        ]

    def delete_custom_food(self, user_id: int, name: str) -> bool:
        with self._connect() as db:
            cursor = db.execute(
                "DELETE FROM custom_foods WHERE user_id=? AND query_norm=?",
                (user_id, self._norm(name)),
            )
        return cursor.rowcount > 0

    # ------------------------------------------------------------- water

    def get_water(self, user_id: int, day: str) -> int:
        with self._connect() as db:
            row = db.execute("SELECT glasses FROM water_logs WHERE user_id=? AND local_date=?", (user_id, day)).fetchone()
        return row["glasses"] if row else 0

    def add_water(self, user_id: int, day: str, delta: int = 1) -> int:
        return self.set_water(user_id, day, self.get_water(user_id, day) + delta)

    def set_water(self, user_id: int, day: str, value: int) -> int:
        glasses = max(0, int(value))
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute(
                "INSERT INTO water_logs(user_id,local_date,glasses) VALUES(?,?,?) "
                "ON CONFLICT(user_id,local_date) DO UPDATE SET glasses=excluded.glasses",
                (user_id, day, glasses),
            )
        return glasses

    def water_range(self, user_id: int, since_day: str) -> dict[str, int]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT local_date, glasses FROM water_logs WHERE user_id=? AND local_date>=? ORDER BY local_date",
                (user_id, since_day),
            ).fetchall()
        return {row["local_date"]: row["glasses"] for row in rows}

    def water_days_at_target(self, user_id: int, target: int, since_day: str) -> int:
        with self._connect() as db:
            row = db.execute(
                "SELECT COUNT(DISTINCT local_date) AS c FROM water_logs WHERE user_id=? AND local_date>=? AND glasses>=?",
                (user_id, since_day, target),
            ).fetchone()
        return row["c"]

    # ------------------------------------------------------------- weight

    def set_weight(self, user_id: int, weight: float) -> str:
        day = self.local_date(user_id)
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute(
                "INSERT INTO weight_logs(user_id,local_date,weight,logged_at) VALUES(?,?,?,?) "
                "ON CONFLICT(user_id,local_date) DO UPDATE SET weight=excluded.weight, logged_at=excluded.logged_at",
                (user_id, day, weight, datetime.now(UTC).isoformat()),
            )
        return day

    def weight_range(self, user_id: int, since_day: str) -> dict[str, float]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT local_date, weight FROM weight_logs WHERE user_id=? AND local_date>=? ORDER BY local_date",
                (user_id, since_day),
            ).fetchall()
        return {row["local_date"]: row["weight"] for row in rows}

    def latest_weight(self, user_id: int) -> tuple[float, str] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT weight, local_date FROM weight_logs WHERE user_id=? ORDER BY local_date DESC LIMIT 1",
                (user_id,),
            ).fetchone()
        return (row["weight"], row["local_date"]) if row else None

    def weight_count(self, user_id: int) -> int:
        with self._connect() as db:
            row = db.execute("SELECT COUNT(*) AS c FROM weight_logs WHERE user_id=?", (user_id,)).fetchone()
        return row["c"]

    # ------------------------------------------------------- achievements

    def achievement_keys(self, user_id: int) -> set[str]:
        with self._connect() as db:
            rows = db.execute("SELECT key FROM achievements WHERE user_id=?", (user_id,)).fetchall()
        return {row["key"] for row in rows}

    def add_achievements(self, user_id: int, keys: list[str]) -> None:
        if not keys:
            return
        self.ensure_user(user_id)
        now = datetime.now(UTC).isoformat()
        with self._connect() as db:
            db.executemany(
                "INSERT OR IGNORE INTO achievements(user_id,key,unlocked_at) VALUES(?,?,?)",
                [(user_id, key, now) for key in keys],
            )

    # ----------------------------------------------------------- recipes

    def save_recipe(
        self,
        user_id: int,
        name: str,
        portions: int,
        totals: tuple[float, float, float, float],
        items: list[tuple[str, float, float, float, float, float]],
    ) -> None:
        self.ensure_user(user_id)
        with self._connect() as db:
            db.execute("DELETE FROM recipes WHERE user_id=? AND name=?", (user_id, name))
            db.execute("DELETE FROM recipe_items WHERE user_id=? AND recipe_name=?", (user_id, name))
            db.execute(
                "INSERT INTO recipes(user_id,name,portions,total_kcal,total_protein,total_fat,total_carbs,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (user_id, name, portions, *totals, datetime.now(UTC).isoformat()),
            )
            db.executemany(
                "INSERT INTO recipe_items(user_id,recipe_name,pos,name,grams,kcal,protein,fat,carbs) VALUES(?,?,?,?,?,?,?,?,?)",
                [
                    (user_id, name, pos, item_name, grams, kcal, protein, fat, carbs)
                    for pos, (item_name, grams, kcal, protein, fat, carbs) in enumerate(items, 1)
                ],
            )

    def list_recipes(self, user_id: int) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT name,portions,total_kcal,total_protein,total_fat,total_carbs FROM recipes WHERE user_id=? ORDER BY name",
                (user_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_recipe(self, user_id: int, name: str) -> dict | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT name,portions,total_kcal,total_protein,total_fat,total_carbs FROM recipes WHERE user_id=? AND name=?",
                (user_id, name),
            ).fetchone()
        return dict(row) if row else None

    def delete_recipe(self, user_id: int, name: str) -> bool:
        with self._connect() as db:
            cursor = db.execute("DELETE FROM recipes WHERE user_id=? AND name=?", (user_id, name))
            db.execute("DELETE FROM recipe_items WHERE user_id=? AND recipe_name=?", (user_id, name))
        return cursor.rowcount > 0

    def recipe_items(self, user_id: int, name: str) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT name,grams,kcal,protein,fat,carbs FROM recipe_items WHERE user_id=? AND recipe_name=? ORDER BY pos",
                (user_id, name),
            ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------ report / backup

    def weekly_report_candidates(self, now_utc: datetime) -> list[dict]:
        with self._connect() as db:
            users = [dict(row) for row in db.execute("SELECT * FROM users WHERE weekly_report=1")]
        candidates = []
        for user in users:
            try:
                local = now_utc.astimezone(ZoneInfo(user["timezone"]))
            except (KeyError, ValueError):
                continue
            if local.weekday() != 6 or not 20 <= local.hour < 23:
                continue
            iso = local.isocalendar()
            week_key = f"{iso.year}-W{iso.week:02d}"
            if user["weekly_report_sent"] != week_key:
                candidates.append({**user, "week_key": week_key})
        return candidates

    def mark_weekly_report_sent(self, user_id: int, week_key: str) -> None:
        with self._connect() as db:
            db.execute("UPDATE users SET weekly_report_sent=? WHERE user_id=?", (week_key, user_id))

    def export_user_json(self, user_id: int) -> dict:
        user = self.get_user(user_id)
        with self._connect() as db:
            food_logs = [dict(row) for row in db.execute("SELECT * FROM food_logs WHERE user_id=? ORDER BY id", (user_id,))]
            water = [dict(row) for row in db.execute("SELECT * FROM water_logs WHERE user_id=?", (user_id,))]
            weight = [dict(row) for row in db.execute("SELECT * FROM weight_logs WHERE user_id=?", (user_id,))]
            achievements = [dict(row) for row in db.execute("SELECT * FROM achievements WHERE user_id=?", (user_id,))]
            aliases = [dict(row) for row in db.execute("SELECT * FROM food_aliases WHERE user_id=?", (user_id,))]
            breakfast = [dict(row) for row in db.execute("SELECT * FROM usual_breakfast WHERE user_id=?", (user_id,))]
            recipes = [dict(row) for row in db.execute("SELECT * FROM recipes WHERE user_id=?", (user_id,))]
            recipe_items = [dict(row) for row in db.execute("SELECT * FROM recipe_items WHERE user_id=?", (user_id,))]
        return {
            "format": "kbju-bot-backup/1",
            "exported_at": datetime.now(UTC).isoformat(),
            "user": user,
            "food_logs": food_logs,
            "water_logs": water,
            "weight_logs": weight,
            "achievements": achievements,
            "food_aliases": aliases,
            "usual_breakfast": breakfast,
            "recipes": recipes,
            "recipe_items": recipe_items,
        }

    def dump_json(self, user_id: int) -> str:
        return json.dumps(self.export_user_json(user_id), ensure_ascii=False, indent=2)

    # ------------------------------------------------------------ reminders

    def users_due_for_reminder(self, now_utc: datetime) -> list[dict]:
        with self._connect() as db:
            users = [dict(row) for row in db.execute("SELECT * FROM users WHERE reminder_time IS NOT NULL")]
        due: list[dict] = []
        for user in users:
            local_now = now_utc.astimezone(ZoneInfo(user["timezone"]))
            if local_now.strftime("%H:%M") == user["reminder_time"] and user["reminder_sent_date"] != local_now.date().isoformat():
                due.append(user)
        return due

    def mark_reminder_sent(self, user_id: int, day: str) -> None:
        with self._connect() as db:
            db.execute("UPDATE users SET reminder_sent_date=? WHERE user_id=?", (day, user_id))

    def users_due_for_water_reminder(self, now_utc: datetime) -> list[dict]:
        """Two slots per day are supported; the marker stores «date HH:MM» so both can fire."""
        with self._connect() as db:
            users = [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM users WHERE water_reminder IS NOT NULL OR water_reminder2 IS NOT NULL"
                )
            ]
        due: list[dict] = []
        for user in users:
            local_now = now_utc.astimezone(ZoneInfo(user["timezone"]))
            hhmm = local_now.strftime("%H:%M")
            times = [value for value in (user.get("water_reminder"), user.get("water_reminder2")) if value]
            stamp = f"{local_now.date().isoformat()} {hhmm}"
            if hhmm in times and user.get("water_reminder_sent_date") != stamp:
                due.append(user)
        return due

    def mark_water_reminder_sent(self, user_id: int, stamp: str) -> None:
        with self._connect() as db:
            db.execute("UPDATE users SET water_reminder_sent_date=? WHERE user_id=?", (stamp, user_id))

    def users_due_for_backup(self, now_utc: datetime) -> list[dict]:
        """Auto-backup: Sunday 21:00-22:00 local, once per ISO week."""
        with self._connect() as db:
            users = [dict(row) for row in db.execute("SELECT * FROM users WHERE auto_backup=1")]
        due: list[dict] = []
        for user in users:
            try:
                local = now_utc.astimezone(ZoneInfo(user["timezone"]))
            except (KeyError, ValueError):
                continue
            if local.weekday() != 6 or not 21 <= local.hour < 22:
                continue
            iso = local.isocalendar()
            week_key = f"{iso.year}-W{iso.week:02d}"
            if user.get("auto_backup_sent") != week_key:
                due.append({**user, "week_key": week_key})
        return due

    def mark_auto_backup_sent(self, user_id: int, week_key: str) -> None:
        with self._connect() as db:
            db.execute("UPDATE users SET auto_backup_sent=? WHERE user_id=?", (week_key, user_id))

    # --------------------------------------------------------------- reset

    def reset_user(self, user_id: int, scope: str = "entries") -> dict[str, int]:
        """Delete diary data; profile, targets, language and settings always stay.

        scope='entries' wipes food logs only; 'all' also wipes water, weight,
        achievements, recipes, the usual breakfast and product memory.
        """
        counts: dict[str, int] = {}
        with self._connect() as db:
            counts["food"] = db.execute("DELETE FROM food_logs WHERE user_id=?", (user_id,)).rowcount
            if scope == "all":
                counts["water"] = db.execute("DELETE FROM water_logs WHERE user_id=?", (user_id,)).rowcount
                counts["weight"] = db.execute("DELETE FROM weight_logs WHERE user_id=?", (user_id,)).rowcount
                counts["achievements"] = db.execute(
                    "DELETE FROM achievements WHERE user_id=?", (user_id,)
                ).rowcount
                db.execute("DELETE FROM recipe_items WHERE user_id=?", (user_id,))
                counts["recipes"] = db.execute("DELETE FROM recipes WHERE user_id=?", (user_id,)).rowcount
                counts["breakfast"] = db.execute(
                    "DELETE FROM usual_breakfast WHERE user_id=?", (user_id,)
                ).rowcount
                counts["aliases"] = db.execute(
                    "DELETE FROM food_aliases WHERE user_id=?", (user_id,)
                ).rowcount
        return counts

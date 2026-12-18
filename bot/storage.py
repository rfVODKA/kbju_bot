from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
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
                """
            )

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

    def add_entry(self, user_id: int, name: str, grams: float, nutrients: tuple[float, float, float, float]) -> LogEntry:
        user = self.get_user(user_id)
        now = datetime.now(timezone.utc)
        local_date = now.astimezone(ZoneInfo(user["timezone"])).date().isoformat()
        with self._connect() as db:
            cursor = db.execute(
                "INSERT INTO food_logs(user_id,local_date,name,grams,kcal,protein,fat,carbs,logged_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (user_id, local_date, name, grams, *nutrients, now.isoformat()),
            )
            entry_id = cursor.lastrowid
        return LogEntry(entry_id, name, grams, *nutrients, now.isoformat())

    def today(self, user_id: int) -> tuple[list[LogEntry], tuple[float, float, float, float]]:
        user = self.get_user(user_id)
        day = datetime.now(ZoneInfo(user["timezone"])).date().isoformat()
        with self._connect() as db:
            rows = db.execute(
                "SELECT id,name,grams,kcal,protein,fat,carbs,logged_at FROM food_logs WHERE user_id=? AND local_date=? ORDER BY id",
                (user_id, day),
            ).fetchall()
        entries = [LogEntry(row["id"], row["name"], row["grams"], row["kcal"], row["protein"], row["fat"], row["carbs"], row["logged_at"]) for row in rows]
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

    def correct_last_today_grams(self, user_id: int, grams: float) -> LogEntry | None:
        if grams <= 0:
            return None
        entries, _ = self.today(user_id)
        if not entries:
            return None
        entry = entries[-1]
        factor = grams / entry.grams if entry.grams else 0
        nutrients = tuple(round(value * factor, 1) for value in (entry.kcal, entry.protein, entry.fat, entry.carbs))
        with self._connect() as db:
            db.execute(
                "UPDATE food_logs SET grams=?,kcal=?,protein=?,fat=?,carbs=? WHERE id=? AND user_id=?",
                (grams, *nutrients, entry.id, user_id),
            )
        return LogEntry(entry.id, entry.name, grams, *nutrients, entry.logged_at)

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

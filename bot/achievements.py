from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING

from .i18n import ACHIEVEMENT_DESCS, ACHIEVEMENT_TITLES, t

if TYPE_CHECKING:
    from .storage import Storage


@dataclass(frozen=True)
class Achievement:
    key: str
    emoji: str
    title: str
    description: str


# (key, emoji) — titles/descriptions live in i18n (RU/EN)
ALL: tuple[tuple[str, str], ...] = (
    ("first_log", "🌱"),
    ("entries50", "🛒"),
    ("streak7", "🔥"),
    ("streak30", "⚡"),
    ("water5", "💧"),
    ("perfect_day", "🎯"),
    ("weigher", "⚖️"),
)


def _localize(key: str, emoji: str, lang: str = "ru") -> Achievement:
    index = 1 if lang == "en" else 0
    return Achievement(key, emoji, ACHIEVEMENT_TITLES[key][index], ACHIEVEMENT_DESCS[key][index])


def earned_keys(storage: Storage, user_id: int) -> set[str]:
    """Which achievements the user has earned by now (pure — does not record anything)."""
    total = storage.total_entries(user_id)
    streak = storage.streak_days(user_id)
    user = storage.get_user(user_id)
    today = date.fromisoformat(storage.local_date(user_id))
    keys: set[str] = set()
    if total >= 1:
        keys.add("first_log")
    if total >= 50:
        keys.add("entries50")
    if streak >= 7:
        keys.add("streak7")
    if streak >= 30:
        keys.add("streak30")
    water_target = user.get("water_target") or 8
    if storage.water_days_at_target(user_id, water_target, (today - timedelta(days=30)).isoformat()) >= 5:
        keys.add("water5")
    if storage.weight_count(user_id) >= 10:
        keys.add("weigher")
    target = user.get("target_kcal")
    if target:
        daily = storage.daily_totals(user_id, (today - timedelta(days=365)).isoformat())
        if any(abs(kcal - target) <= target * 0.05 for kcal, _count in daily.values()):
            keys.add("perfect_day")
    return keys


def evaluate(storage: Storage, user_id: int, lang: str = "ru") -> list[Achievement]:
    earned = earned_keys(storage, user_id)
    return [_localize(key, emoji, lang) for key, emoji in ALL if key in earned]


def all_earned(storage: Storage, user_id: int, lang: str = "ru") -> list[Achievement]:
    return evaluate(storage, user_id, lang)


def newly_unlocked(storage: Storage, user_id: int, lang: str = "ru") -> list[Achievement]:
    """Earned but not yet recorded achievements — records them so each is announced once."""
    known = storage.achievement_keys(user_id)
    fresh = [key for key, _emoji in ALL if key in earned_keys(storage, user_id) and key not in known]
    if fresh:
        storage.add_achievements(user_id, fresh)
    return [_localize(key, dict(ALL)[key], lang) for key in fresh]


def progress_line(storage: Storage, user_id: int, lang: str = "ru") -> str:
    earned = evaluate(storage, user_id, lang)
    if not earned:
        return t("fmt.badges_empty", lang, total=len(ALL))
    return t("fmt.badges", lang, earned=len(earned), total=len(ALL), emojis="".join(a.emoji for a in earned))

import unittest
from datetime import date, timedelta
from types import SimpleNamespace

from bot.formatting import (
    day_totals,
    fmt_num,
    group_by_meal,
    macros_line,
    ordered_entries,
    plural_days,
    progress_bar,
    streak_line,
    target_status,
    time_hhmm,
    today_text,
    water_line,
    week_text,
    weight_line,
)


def make_entry(name="Банан", grams=120, kcal=107, logged_at="2026-12-18T10:00:00+00:00"):
    return SimpleNamespace(name=name, grams=grams, kcal=kcal, protein=1.3, fat=0.4, carbs=27.4, logged_at=logged_at)


class BarTests(unittest.TestCase):
    def test_half(self):
        self.assertEqual(progress_bar(500, 1000), "▓▓▓▓▓░░░░░ 50%")

    def test_zero_target(self):
        self.assertEqual(progress_bar(100, None), "")
        self.assertEqual(progress_bar(100, 0), "")

    def test_empty_day(self):
        self.assertEqual(progress_bar(0, 2000), "░░░░░░░░░░ 0%")

    def test_over_target_shows_full_bar_and_percent(self):
        self.assertEqual(progress_bar(3000, 2000), "▓▓▓▓▓▓▓▓▓▓ 150%")

    def test_full(self):
        self.assertEqual(progress_bar(2000, 2000), "▓▓▓▓▓▓▓▓▓▓ 100%")


class StatusTests(unittest.TestCase):
    def test_remaining(self):
        self.assertEqual(target_status(1743, 2000), "Осталось 257 ккал")

    def test_over(self):
        self.assertEqual(target_status(2120, 2000), "Перебор на 120 ккал")

    def test_no_target(self):
        self.assertIsNone(target_status(1743, None))
        self.assertIsNone(target_status(1743, 0))


class PluralTests(unittest.TestCase):
    def test_days(self):
        self.assertEqual(plural_days(1), "день")
        self.assertEqual(plural_days(2), "дня")
        self.assertEqual(plural_days(4), "дня")
        self.assertEqual(plural_days(5), "дней")
        self.assertEqual(plural_days(11), "дней")
        self.assertEqual(plural_days(21), "день")
        self.assertEqual(plural_days(22), "дня")
        self.assertEqual(plural_days(25), "дней")

    def test_streak_line(self):
        self.assertEqual(streak_line(0), "")
        self.assertEqual(streak_line(5), "🔥 Стрик: 5 дней подряд")
        self.assertIn("1 день", streak_line(1))


class WaterTests(unittest.TestCase):
    def test_water_line(self):
        line = water_line(3)
        self.assertIn("💧 Вода: 3/8", line)
        # 3/8 = 37.5% rounds up to 4 blocks of 10
        self.assertIn("▓▓▓▓░░░░░░", line)

    def test_water_zero(self):
        self.assertIn("0/8", water_line(0))


class TimeTests(unittest.TestCase):
    def test_converts_to_user_timezone(self):
        self.assertEqual(time_hhmm("2026-12-18T10:00:00+00:00", "Europe/Moscow"), "13:00")

    def test_utc(self):
        self.assertEqual(time_hhmm("2026-12-18T23:30:00+00:00", "UTC"), "23:30")

    def test_invalid(self):
        self.assertEqual(time_hhmm("not-a-date", "UTC"), "--:--")


class DayTotalsTests(unittest.TestCase):
    def test_sums(self):
        totals = day_totals([make_entry(kcal=100), make_entry(kcal=250.5)])
        self.assertEqual(totals, (350.5, 2.6, 0.8, 54.8))


class TodayTextTests(unittest.TestCase):
    USER = {
        "timezone": "UTC",
        "target_kcal": 2000,
        "target_protein": 120,
        "target_fat": 70,
        "target_carbs": 220,
    }

    def test_full_day(self):
        text = today_text([make_entry()], self.USER, water_glasses=3, streak=5)
        self.assertIn("1. Банан — 120 г · 107 ккал (10:00)", text)
        self.assertIn("Итого:", text)
        self.assertIn("▓░░░░░░░░░ 5%", text)  # 107/2000 = 5%
        self.assertIn("Осталось", text)
        self.assertIn("💧 Вода: 3/8", text)
        self.assertIn("🔥 Стрик: 5 дней подряд", text)
        self.assertIn("Цели:", text)

    def test_numbering_multiple_entries(self):
        text = today_text([make_entry(), make_entry(name="Яблоко", kcal=52)], self.USER, 0, 0)
        self.assertIn("1. Банан", text)
        self.assertIn("2. Яблоко", text)

    def test_empty_day(self):
        text = today_text([], self.USER, water_glasses=0, streak=2)
        self.assertIn("ничего не записано", text)
        self.assertIn("💧 Вода: 0/8", text)
        self.assertIn("🔥 Стрик: 2 дня подряд", text)

    def test_no_targets(self):
        user = {"timezone": "UTC", "target_kcal": None, "target_protein": None, "target_fat": None, "target_carbs": None}
        text = today_text([make_entry()], user, 0, 0)
        self.assertNotIn("Цели:", text)
        self.assertNotIn("Осталось", text)

    def test_over_target(self):
        text = today_text([make_entry(kcal=2500)], self.USER, 0, 0)
        self.assertIn("Перебор на 500 ккал", text)


class WeekTextTests(unittest.TestCase):
    def build_dates(self, today: str) -> list[str]:
        today_date = date.fromisoformat(today)
        return [(today_date - timedelta(days=offset)).isoformat() for offset in range(6, -1, -1)]

    def test_average_and_chart(self):
        today = "2026-12-18"
        dates = self.build_dates(today)
        daily = {"2026-12-18": (1500.0, 3), "2026-12-17": (2100.0, 5)}
        text = week_text(daily, dates, target=2000, streak=2, water={"2026-12-18": 4})
        self.assertIn("Среднее: <b>1800</b> ккал/день (цель 2000)", text)
        self.assertIn("🔥 Стрик: 2 дня подряд", text)
        self.assertIn("Записей: 8", text)
        self.assertIn("нет записей", text)
        self.assertIn("Сегодня 18.12", text)
        self.assertIn("Сб 12.12", text)  # 7 days back from 2026-12-18
        self.assertIn("💧 Вода в среднем: 4.0/8 стаканов/день", text)

    def test_empty_week(self):
        today = "2026-12-18"
        dates = self.build_dates(today)
        text = week_text({}, dates, target=None, streak=0)
        self.assertIn("Среднее: <b>0</b> ккал/день", text)
        self.assertNotIn("Стрик", text)
        self.assertEqual(text.count("нет записей"), 7)

    def test_no_water(self):
        today = "2026-12-18"
        dates = self.build_dates(today)
        text = week_text({"2026-12-18": (1000.0, 1)}, dates, target=None, streak=1)
        self.assertNotIn("Вода в среднем", text)


class MealGroupingTests(unittest.TestCase):
    def entry(self, name, meal):
        entry = make_entry(name=name)
        entry.meal = meal
        return entry

    def test_group_order(self):
        entries = [
            self.entry("Борщ", "ужин"),
            self.entry("Овсянка", "завтрак"),
            self.entry("Банан", "обед"),
            self.entry("Чай", ""),
        ]
        groups = group_by_meal(entries)
        self.assertEqual([meal for meal, _ in groups], ["завтрак", "обед", "ужин", ""])
        ordered = ordered_entries(entries)
        self.assertEqual([entry.name for entry in ordered], ["Овсянка", "Банан", "Борщ", "Чай"])

    def test_today_text_headers_and_numbering(self):
        entries = [self.entry("Борщ", "ужин"), self.entry("Овсянка", "завтрак")]
        text = today_text(entries, {"timezone": "UTC", "target_kcal": None, "target_protein": None, "target_fat": None, "target_carbs": None}, 0, 0)
        self.assertIn("🌅 Завтрак", text)
        self.assertIn("🌙 Ужин", text)
        self.assertLess(text.index("1. Овсянка"), text.index("2. Борщ"))

    def test_missing_meal_attr_is_tolerated(self):
        # SimpleNamespace entries from older tests have no meal attribute at all.
        text = today_text([make_entry()], {"timezone": "UTC"}, 0, 0)
        self.assertIn("1. Банан", text)


class WeightTests(unittest.TestCase):
    def test_single_point(self):
        self.assertEqual(weight_line({"2026-12-19": 75.5}), "⚖️ Вес: 75.5 кг")

    def test_delta(self):
        line = weight_line({"2026-12-13": 75.8, "2026-12-19": 75.2})
        self.assertEqual(line, "⚖️ Вес: 75.2 кг (-0.6 за неделю)")

    def test_gain(self):
        line = weight_line({"2026-12-13": 75.0, "2026-12-19": 75.3})
        self.assertIn("+0.3", line)

    def test_week_text_includes_weight(self):
        today = date(2026, 12, 18)
        dates = [(today - timedelta(days=offset)).isoformat() for offset in range(6, -1, -1)]
        text = week_text({"2026-12-18": (1500.0, 3)}, dates, target=None, streak=1, weight={"2026-12-18": 75.5})
        self.assertIn("⚖️ Вес: 75.5 кг", text)


class WaterTargetTests(unittest.TestCase):
    def test_custom_target_in_today(self):
        user = {"timezone": "UTC", "water_target": 12, "target_kcal": None, "target_protein": None, "target_fat": None, "target_carbs": None}
        text = today_text([make_entry()], user, water_glasses=5, streak=0)
        self.assertIn("💧 Вода: 5/12", text)

    def test_default_target(self):
        text = today_text([make_entry()], {"timezone": "UTC"}, water_glasses=5, streak=0)
        self.assertIn("💧 Вода: 5/8", text)


class MiscTests(unittest.TestCase):
    def test_fmt_num(self):
        self.assertEqual(fmt_num(120), "120")
        self.assertEqual(fmt_num(1743.0), "1743")
        self.assertEqual(fmt_num(107.5), "107.5")

    def test_macros_line(self):
        self.assertEqual(macros_line(1743, 62, 48, 240), "1743 ккал · Б 62 г · Ж 48 г · У 240 г")


if __name__ == "__main__":
    unittest.main()

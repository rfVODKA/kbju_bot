from __future__ import annotations

import html
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .i18n import lang_of, t

WATER_TARGET = 8
WEEKDAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
MEAL_ORDER = ("завтрак", "обед", "ужин", "перекус")
MEAL_EMOJI = {"завтрак": "🌅", "обед": "☀️", "ужин": "🌙", "перекус": "🍎", "": "🍽"}
MACRO_LABELS = {"ru": ("Б", "Ж", "У"), "en": ("P", "F", "C")}
SPARK_GLYPHS = "▁▂▃▄▅▆▇█"


def group_by_meal(entries: list) -> list[tuple[str, list]]:
    """Group entries under meal headers in eating order; unknown/no meal goes last."""
    buckets: dict[str, list] = {meal: [] for meal in (*MEAL_ORDER, "")}
    for entry in entries:
        meal = (getattr(entry, "meal", "") or "").lower()
        buckets[meal if meal in buckets else ""].append(entry)
    return [(meal, buckets[meal]) for meal in (*MEAL_ORDER, "") if buckets[meal]]


def ordered_entries(entries: list) -> list:
    """The exact order in which entries are numbered on screen (used by /delete and /edit)."""
    return [entry for _, group in group_by_meal(entries) for entry in group]


def meal_title(meal: str, lang: str = "ru") -> str:
    return t(f"meal.{meal}", lang)


def fmt_num(value: float) -> str:
    return f"{value:g}"


def macros_line(kcal: float, protein: float, fat: float, carbs: float, lang: str = "ru") -> str:
    return t(
        "fmt.macros",
        lang,
        kcal=fmt_num(kcal),
        protein=fmt_num(protein),
        fat=fmt_num(fat),
        carbs=fmt_num(carbs),
    )


def sparkline(values: list[float]) -> str:
    if not values:
        return ""
    low, high = min(values), max(values)
    if high <= low:
        return SPARK_GLYPHS[4] * len(values)
    return "".join(SPARK_GLYPHS[round((value - low) / (high - low) * 7)] for value in values)


def _bar(ratio: float, width: int = 10) -> str:
    filled = min(width, max(0, round(ratio * width)))
    return "▓" * filled + "░" * (width - filled)


def progress_bar(current: float, target: float | None, width: int = 10) -> str:
    if not target or target <= 0:
        return ""
    ratio = current / target
    return f"{_bar(ratio, width)} {round(ratio * 100)}%"


def target_status(total_kcal: float, target_kcal: float | None, lang: str = "ru") -> str | None:
    if not target_kcal or target_kcal <= 0:
        return None
    delta = round(target_kcal - total_kcal)
    if delta >= 0:
        return t("fmt.remaining", lang, n=fmt_num(delta))
    return t("fmt.over", lang, n=fmt_num(-delta))


def plural_days(count: int, lang: str = "ru") -> str:
    count = abs(int(count))
    if lang == "en":
        return "day" if count == 1 else "days"
    if count % 10 == 1 and count % 100 != 11:
        return "день"
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return "дня"
    return "дней"


def plural_entries(count: int, lang: str = "ru") -> str:
    count = abs(int(count))
    if lang == "en":
        return "item" if count == 1 else "items"
    if count % 10 == 1 and count % 100 != 11:
        return "запись"
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return "записи"
    return "записей"


def streak_line(streak: int, lang: str = "ru") -> str:
    if streak <= 0:
        return ""
    return t("fmt.streak", lang, n=streak, days=plural_days(streak, lang))


def water_line(glasses: int, target: int = WATER_TARGET, lang: str = "ru") -> str:
    return t("fmt.water", lang, glasses=glasses, target=target, bar=_bar(glasses / target)).rstrip()


def time_hhmm(logged_at: str, tz_name: str) -> str:
    try:
        moment = datetime.fromisoformat(logged_at)
        return moment.astimezone(ZoneInfo(tz_name)).strftime("%H:%M")
    except (ValueError, TypeError, KeyError):
        return "--:--"


def day_totals(entries: list) -> tuple[float, float, float, float]:
    return tuple(round(sum(getattr(entry, field) for entry in entries), 1) for field in ("kcal", "protein", "fat", "carbs"))


def today_text(
    entries: list,
    user: dict,
    water_glasses: int,
    streak: int,
    heading: str | None = None,
    lang: str | None = None,
    past_day: bool = False,
) -> str:
    lang = lang or lang_of(user)
    tz_name = user["timezone"]
    lines = [heading or t("fmt.today", lang, tz=tz_name)]
    streak_part = streak_line(streak, lang)
    if streak_part and not past_day:
        lines[0] += f" · {streak_part}"
    if not entries:
        lines.append(t("fmt.no_entries_day" if past_day else "fmt.no_entries", lang))
    else:
        lines.append("")
        index = 0
        for meal, group in group_by_meal(entries):
            lines.append(f"<b>{MEAL_EMOJI.get(meal, '🍽')} {meal_title(meal, lang)}</b>")
            for entry in group:
                index += 1
                lines.append(
                    f"{index}. {html.escape(entry.name)} — {fmt_num(entry.grams)} г · {fmt_num(entry.kcal)} ккал "
                    f"({time_hhmm(entry.logged_at, tz_name)})"
                )
        totals = day_totals(entries)
        lines.append("")
        lines.append(t("fmt.total", lang, line=macros_line(*totals, lang)))
        target = user.get("target_kcal")
        bar = progress_bar(totals[0], target)
        if bar:
            lines.append(bar)
        status = target_status(totals[0], target, lang)
        if status:
            lines.append(f"<b>{status}</b>")
        lines.extend(_macro_lines(user, totals, lang))
    water_target = user.get("water_target") or WATER_TARGET
    lines.append(water_line(water_glasses, water_target, lang))
    if past_day:
        lines.append(t("fmt.past_day_note", lang))
    targets = (user.get("target_kcal"), user.get("target_protein"), user.get("target_fat"), user.get("target_carbs"))
    if any(value is not None for value in targets):
        labels = ("ккал", "Б", "Ж", "У") if lang == "ru" else ("kcal", "P", "F", "C")
        items = " · ".join(
            f"{label} {fmt_num(value) if value is not None else '—'}"
            for label, value in zip(labels, targets, strict=True)
        )
        lines.append(t("fmt.goals", lang, items=items))
    return "\n".join(lines)


def _macro_lines(user: dict, totals: tuple[float, float, float, float], lang: str) -> list[str]:
    """Per-macro progress lines (Б/Ж/У) when macro goals are set."""
    labels = MACRO_LABELS[lang]
    values = totals[1:]
    keys = ("target_protein", "target_fat", "target_carbs")
    lines = []
    for label, value, key in zip(labels, values, keys, strict=True):
        target = user.get(key)
        if target:
            lines.append(t("fmt.macro_line", lang, label=label, value=fmt_num(value), target=fmt_num(target), bar=progress_bar(value, target)))
    return lines


def weight_line(weight_points: dict[str, float], lang: str = "ru") -> str:
    values = [weight_points[iso] for iso in sorted(weight_points)]
    latest = values[-1]
    if len(values) < 2:
        return t("fmt.weight", lang, weight=fmt_num(latest))
    delta = latest - values[0]
    sign = "+" if delta > 0 else ""
    return t("fmt.weight_week", lang, weight=fmt_num(latest), sign=sign, delta=fmt_num(round(delta, 1)))


def weight_spark_line(weight_points: dict[str, float], days: int, lang: str = "ru") -> str:
    values = [weight_points[iso] for iso in sorted(weight_points)]
    if len(values) < 2:
        return ""
    return t(
        "fmt.weight_spark",
        lang,
        days=days,
        first=fmt_num(values[0]),
        last=fmt_num(values[-1]),
        spark=sparkline(values),
        min=fmt_num(min(values)),
        max=fmt_num(max(values)),
    )


def week_text(
    daily: dict[str, tuple[float, int]],
    dates: list[str],
    target: float | None,
    streak: int,
    water: dict[str, int] | None = None,
    weight: dict[str, float] | None = None,
    water_target: int = WATER_TARGET,
    previous_daily: dict[str, tuple[float, int]] | None = None,
    show_bars: bool = True,
    lang: str = "ru",
) -> str:
    active = [(iso, daily[iso][0]) for iso in dates if iso in daily]
    average = sum(kcal for _, kcal in active) / len(active) if active else 0
    entry_count = sum(daily[iso][1] for iso in dates if iso in daily)
    lines = [t("fmt.stats_title", lang, days=len(dates)), ""]
    average_line = t("fmt.stats_avg", lang, avg=fmt_num(round(average)))
    if target:
        average_line += t("fmt.stats_target", lang, target=fmt_num(target))
    lines.append(average_line)
    compare = _compare_line(daily, dates, previous_daily, lang)
    if compare:
        lines.append(compare)
    streak_part = streak_line(streak, lang)
    if streak_part:
        lines.append(streak_part)
    lines.append(t("fmt.stats_entries", lang, count=entry_count))
    lines.append("")
    if show_bars:
        max_value = max([target or 0, *(kcal for _, kcal in active), 1])
        today_iso = dates[-1]
        for iso in dates:
            label = f"{_day_label(iso, today_iso, lang):<13}"
            if iso in daily:
                kcal = daily[iso][0]
                lines.append(f"{label} {_bar(kcal / max_value)} {fmt_num(round(kcal))}")
            else:
                lines.append(f"{label} {t('fmt.stats_no_data', lang)}")
    else:
        values = [daily.get(iso, (0.0, 0))[0] for iso in dates]
        lines.append(t("fmt.kcal_spark", lang, spark=sparkline(values)))
    if weight:
        points = {iso: weight[iso] for iso in dates if iso in weight}
        if points:
            lines.append("")
            if len(dates) <= 7:
                lines.append(weight_line(points, lang))
            else:
                lines.append(weight_spark_line(points, len(dates), lang))
    if water:
        glasses = [water[iso] for iso in dates if iso in water]
        if glasses:
            lines.append("")
            lines.append(
                t("fmt.stats_water", lang, avg=f"{sum(glasses) / len(glasses):.1f}", target=water_target)
            )
    return "\n".join(lines)


def _compare_line(
    daily: dict[str, tuple[float, int]],
    dates: list[str],
    previous_daily: dict[str, tuple[float, int]] | None,
    lang: str,
) -> str:
    if not previous_daily or not dates:
        return ""
    window = len(dates)
    start = date.fromisoformat(dates[0])
    prev_dates = [(start - timedelta(days=window - offset)).isoformat() for offset in range(window)]
    prev_values = [previous_daily[iso][0] for iso in prev_dates if iso in previous_daily]
    cur_values = [daily[iso][0] for iso in dates if iso in daily]
    if not prev_values or not cur_values:
        return ""
    prev_avg = sum(prev_values) / len(prev_values)
    cur_avg = sum(cur_values) / len(cur_values)
    if prev_avg <= 0:
        return ""
    pct = round((cur_avg - prev_avg) / prev_avg * 100)
    sign = "+" if pct > 0 else ""
    return t("fmt.stats_compare", lang, sign=sign, pct=pct)


def _day_label(iso: str, today_iso: str, lang: str = "ru") -> str:
    moment = date.fromisoformat(iso)
    stamped = f"{moment.day:02d}.{moment.month:02d}"
    if iso == today_iso:
        return t("fmt.stats_today", lang, date=stamped)
    weekday = WEEKDAYS[moment.weekday()] if lang == "ru" else moment.strftime("%a")
    return f"{weekday} {stamped}"

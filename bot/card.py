from __future__ import annotations

import io
from datetime import date

from PIL import Image, ImageDraw, ImageFont

from .i18n import t

W, H = 880, 620
BG = (13, 17, 23)
FG = (233, 236, 239)
DIM = (139, 148, 158)
BAR_BG = (24, 28, 34)
ACCENT = (31, 199, 120)
FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
)
MONTHS_RU = {
    1: "янв",
    2: "фев",
    3: "мар",
    4: "апр",
    5: "мая",
    6: "июн",
    7: "июл",
    8: "авг",
    9: "сен",
    10: "окт",
    11: "ноя",
    12: "дек",
}


def _font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_PATHS:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _text(draw: ImageDraw.ImageDraw, xy, s: str, font, fill=FG, anchor=None) -> None:
    draw.text(xy, s, font=font, fill=fill, anchor=anchor)


def _day_label(day: str, lang: str) -> str:
    try:
        moment = date.fromisoformat(day)
    except ValueError:
        return day
    if lang == "en":
        return moment.strftime("%d %b %Y")
    return f"{moment.day} {MONTHS_RU[moment.month]} {moment.year}"


def render_day_card(
    *,
    day: str,
    totals: tuple[float, float, float, float],
    target: float | None,
    entries: list[tuple[str, float]],
    water: tuple[int, int],
    streak: int,
    weight: float | None = None,
    badges: int = 0,
    lang: str = "ru",
) -> bytes:
    """Render the day card. `entries` are (name, grams) pairs in display order."""
    kcal, protein, fat, carbs = totals
    water_glasses, water_target = water

    image = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(image)
    title_font, big_font, body_font, small_font = _font(30), _font(58), _font(20), _font(17)

    _text(draw, (40, 36), f"KBJU · {_day_label(day, lang)}", title_font, FG)
    right_bits = [t("fmt.card_footer_streak", lang, n=streak), f"💧 {water_glasses}/{water_target}"]
    if weight is not None:
        right_bits.append(t("fmt.card_weight", lang, w=f"{weight:g}"))
    if badges:
        right_bits.append(f"🏅 ×{badges}")
    _text(draw, (W - 40, 44), " · ".join(right_bits), body_font, DIM, anchor="ra")

    _text(draw, (40, 130), t("fmt.card_kcal", lang, kcal=round(kcal)), big_font, FG)
    if target:
        _text(draw, (W - 40, 150), f"/ {target:g}", body_font, DIM, anchor="ra")

    # three macro bars (scaled to per-gram maxima — macro targets are not in the contract)
    bar_specs = (
        (t("fmt.card_bar_protein", lang), protein, 200.0, ACCENT),
        (t("fmt.card_bar_fat", lang), fat, 80.0, (255, 185, 0)),
        (t("fmt.card_bar_carbs", lang), carbs, 300.0, (88, 166, 255)),
    )
    for index, (label, value, maximum, color) in enumerate(bar_specs):
        y = 230 + index * 64
        _text(draw, (40, y), label, body_font, FG)
        _text(draw, (W - 40, y), f"{value:g} г", body_font, DIM, anchor="ra")
        x0, x1 = 40, W - 40
        draw.rounded_rectangle((x0, y + 30, x1, y + 46), radius=8, fill=BAR_BG)
        filled = max(0, min(x1 - x0, round((x1 - x0) * min(value / maximum, 1.0))))
        if filled > 0:
            draw.rounded_rectangle((x0, y + 30, x0 + filled, y + 46), radius=8, fill=color)

    # food list
    y = 430
    for name, grams in entries[:6]:
        line = f"🍽 {name} — {grams:g} г"
        if len(line) > 70:
            line = line[:67] + "…"
        _text(draw, (40, y), line, small_font, FG)
        y += 24
    if len(entries) > 6:
        _text(draw, (40, y), f"… и ещё {len(entries) - 6}", small_font, DIM)

    _text(draw, (W - 40, H - 34), "KBJU Bot", small_font, DIM, anchor="ra")
    footer = t("fmt.card_footer_kcal", lang, kcal=round(kcal))
    if target:
        footer += f" / {target:g}"
    _text(draw, (40, H - 34), footer, small_font, DIM)

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def card_caption(entries: list, lang: str = "ru") -> str:
    from .formatting import plural_entries  # noqa: PLC0415 — avoids import cycle at module load

    count = len(entries)
    return f"{count} {plural_entries(count, lang)}"


__all__ = ["card_caption", "render_day_card"]

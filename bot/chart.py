from __future__ import annotations

import io
from datetime import date

from PIL import Image, ImageDraw, ImageFont

from .i18n import t

W, H = 880, 620
BG = (13, 17, 23)
FG = (233, 236, 239)
DIM = (139, 148, 158)
GRID = (36, 41, 48)
BAR_OK = (31, 199, 120)
BAR_OVER = (255, 185, 0)
BAR_EMPTY = (44, 50, 58)
TARGET = (255, 107, 107)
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


def _day_label(iso: str, lang: str) -> str:
    moment = date.fromisoformat(iso)
    if lang == "en":
        return moment.strftime("%d.%m")
    return f"{moment.day:02d}.{moment.month:02d}"


def render_calorie_chart(
    daily: dict[str, tuple[float, int]],
    dates: list[str],
    target: float | None,
    lang: str = "ru",
) -> bytes:
    """Render a bar chart of kcal per day with a dashed target line (PNG)."""
    values = [daily.get(iso, (0.0, 0))[0] for iso in dates]
    peak = max([target or 0, *values, 1])
    top = peak * 1.15

    image = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(image)
    title_font, body_font, small_font = _font(30), _font(19), _font(15)

    draw.text((40, 34), t("fmt.chart_title", lang, days=len(dates)), font=title_font, fill=FG)

    plot_left, plot_right = 80, W - 40
    plot_top, plot_bottom = 100, H - 80

    def y_of(value: float) -> float:
        return plot_bottom - (value / top) * (plot_bottom - plot_top)

    # grid + y labels (0, half, top rounded)
    for fraction in (0.0, 0.5, 1.0):
        value = top * fraction
        y = y_of(value)
        draw.line((plot_left, y, plot_right, y), fill=GRID, width=1)
        label = f"{round(value):,}".replace(",", " ")
        draw.text((plot_left - 10, y), label, font=small_font, fill=DIM, anchor="rm")

    slot = (plot_right - plot_left) / max(len(dates), 1)
    bar_width = max(6, int(slot * 0.62))
    for index, (iso, value) in enumerate(zip(dates, values, strict=True)):
        center = plot_left + slot * (index + 0.5)
        if value <= 0:
            draw.rectangle(
                (center - bar_width / 2, plot_bottom - 3, center + bar_width / 2, plot_bottom),
                fill=BAR_EMPTY,
            )
        else:
            y = y_of(value)
            color = BAR_OK if target is None or value <= target else BAR_OVER
            draw.rounded_rectangle(
                (center - bar_width / 2, y, center + bar_width / 2, plot_bottom),
                radius=4,
                fill=color,
            )
        if index % 2 == 0 or len(dates) <= 7:
            draw.text(
                (center, plot_bottom + 12),
                _day_label(iso, lang),
                font=small_font,
                fill=DIM,
                anchor="ma",
            )

    # dashed target line + label
    if target:
        y = y_of(target)
        x = plot_left
        while x < plot_right:
            draw.line((x, y, min(x + 12, plot_right), y), fill=TARGET, width=2)
            x += 22
        draw.text(
            (plot_right, y - 8),
            t("fmt.chart_target", lang, n=f"{target:g}"),
            font=body_font,
            fill=TARGET,
            anchor="rs",
        )

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


__all__ = ["render_calorie_chart"]

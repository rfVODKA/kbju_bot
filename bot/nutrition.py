from __future__ import annotations

import asyncio
import json
import re
import time
import unicodedata
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx

OFF_BASE = "https://world.openfoodfacts.org"


@dataclass(frozen=True)
class Food:
    name: str
    kcal: float
    protein: float
    fat: float
    carbs: float
    source: str = "Open Food Facts"
    barcode: str | None = None
    piece_grams: float | None = None


@dataclass(frozen=True)
class FoodRequest:
    query: str
    grams: float
    amount_was_given: bool


@dataclass(frozen=True)
class FoodItem:
    """One product from a (possibly multi-product) message."""

    query: str
    grams: float | None = None
    pieces: float | None = None
    portion_word: str | None = None
    explicit_amount: bool = False
    raw: str = ""
    meal: str | None = None


_AMOUNT = re.compile(
    r"(?<!\w)(\d+(?:[.,]\d+)?)\s*(кг|килограмм(?:а|ов)?|грамм(?:а|ов)?|гр|г|мл|л|литр(?:а|ов)?)(?!\w)",
    re.IGNORECASE,
)


def _amount_value(quantity: str, unit: str) -> float:
    value = float(quantity.replace(",", "."))
    unit = unit.lower()
    if unit in {"кг", "л"} or unit.startswith("килограмм") or unit.startswith("литр"):
        return value * 1000
    return value


def parse_food_request(text: str) -> FoodRequest:
    """Extract a food description and optional metric amount (ml treated as g)."""
    amount = 100.0
    given = False
    match = _AMOUNT.search(text)
    query = text
    if match:
        amount = _amount_value(match.group(1), match.group(2))
        query = (text[:match.start()] + " " + text[match.end():]).strip(" ,.-")
        given = True
    # Product descriptions are searched without case or surrounding whitespace.
    query = re.sub(r"\s+", " ", query).strip()
    return FoodRequest(query=query, grams=amount, amount_was_given=given)


@lru_cache(maxsize=4096)
def _normalize(text: str) -> str:
    text = text.lower().replace("ё", "е")
    text = unicodedata.normalize("NFKC", text)
    return re.sub(r"[^\w%]+", " ", text).strip()


_LATIN_TO_CYRILLIC = {
    "a": "а", "b": "б", "c": "с", "d": "д", "e": "е", "f": "ф",
    "g": "г", "h": "х", "i": "и", "j": "дж", "k": "к", "l": "л",
    "m": "м", "n": "н", "o": "о", "p": "р", "q": "к", "r": "р",
    "s": "с", "t": "т", "u": "у", "v": "в", "w": "в", "x": "кс",
    "y": "у", "z": "з",
}


def _transliterate(text: str) -> str:
    """Map Latin letters to Cyrillic look-alikes (bueno -> буэно, snickers -> сникерс)."""
    return "".join(_LATIN_TO_CYRILLIC.get(char, char) for char in text)


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, 1):
        current = [i]
        for j, char_b in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (char_a != char_b)))
        previous = current
    return previous[-1]


def _load_local_foods() -> list[tuple[Food, list[str]]]:
    path = Path(__file__).with_name("foods.json")
    records = json.loads(path.read_text(encoding="utf-8"))
    return [
        (
            Food(
                record["name"],
                record["kcal"],
                record["protein"],
                record["fat"],
                record["carbs"],
                "Локальный справочник",
                None,
                record.get("piece_grams"),
            ),
            record["aliases"],
        )
        for record in records
    ]


LOCAL_FOODS = _load_local_foods()


def _score_variant(variant: str, value: str) -> int:
    if variant == value:
        return 100
    if value in variant or variant in value:
        # Closer lengths = better match: "сахар" in "сахара" beats
        # "сахара" inside "кофе с молоком без сахара".
        ratio = min(len(variant), len(value)) / max(len(variant), len(value))
        return 60 + round(5 * ratio)
    query_words = set(variant.split())
    candidate_words = value.split()
    common = query_words.intersection(candidate_words)
    fuzzy: set[str] = set()
    for query_word in query_words:
        if len(query_word) < 4:
            continue
        for candidate in candidate_words:
            if len(candidate) < 4:
                continue
            if query_word[:5] == candidate[:5] or _levenshtein(query_word, candidate) <= (
                1 if min(len(query_word), len(candidate)) < 7 else 2
            ):
                fuzzy.add(query_word)
                break
    # A fuzzy hit on the food's own one-word name ("молока" -> "молоко") beats
    # a hit on an ingredient word inside a multi-word alias ("блины на молоке").
    single_word_bonus = 3 if len(candidate_words) == 1 else 0
    return len(common) * 10 + len(fuzzy) * (7 + single_word_bonus)


@lru_cache(maxsize=2048)
def _local_search_cached(query: str) -> tuple[tuple[int, Food], ...]:
    normalized = _normalize(query)
    if not normalized:
        return ()
    variants = {normalized}
    transliterated = _transliterate(normalized)
    if transliterated != normalized:
        variants.add(transliterated)
    scored: list[tuple[int, Food]] = []
    for food, aliases in LOCAL_FOODS:
        score = 0
        for alias in [food.name, *aliases]:
            value = _normalize(alias)
            for variant in variants:
                score = max(score, _score_variant(variant, value))
        if score:
            scored.append((score, food))
    scored.sort(key=lambda item: (-item[0], item[1].name))
    return tuple(scored[:5])


def local_search_scored(query: str) -> list[tuple[int, Food]]:
    # The cached result is immutable (tuple); the list copy protects the cache from mutation.
    return list(_local_search_cached(query))


def local_search(query: str) -> list[Food]:
    return [food for _, food in local_search_scored(query)]


def fuzzy_best(query: str) -> Food | None:
    """Closest local food by edit distance — approximate estimate when nothing exact found."""
    normalized = _normalize(query)
    if len(normalized) < 4:
        return None
    best: Food | None = None
    best_distance: int | None = None
    for food, aliases in LOCAL_FOODS:
        for alias in [food.name, *aliases]:
            value = _normalize(alias)
            distance = _levenshtein(normalized, value)
            for query_word in normalized.split():
                if len(query_word) < 4:
                    continue
                for candidate_word in value.split():
                    if len(candidate_word) < 4:
                        continue
                    distance = min(distance, _levenshtein(query_word, candidate_word))
            if best_distance is None or distance < best_distance:
                best_distance = distance
                best = food
    threshold = max(2, len(normalized) // 4)
    if best is not None and best_distance is not None and best_distance <= threshold:
        return best
    return None


_NUMBER_WORDS = {
    "один": 1.0, "одна": 1.0, "одно": 1.0, "одну": 1.0,
    "два": 2.0, "две": 2.0,
    "три": 3.0, "четыре": 4.0, "пять": 5.0, "шесть": 6.0,
    "семь": 7.0, "восемь": 8.0, "девять": 9.0, "десять": 10.0,
    "половина": 0.5, "половинка": 0.5, "половину": 0.5, "половинку": 0.5,
}

_PORTION_GRAMS: list[tuple[re.Pattern[str], float, str]] = [
    (re.compile(r"чайн\w*\s+ложк\w*"), 5.0, "чайная ложка"),
    (re.compile(r"ложк\w*"), 15.0, "ложка"),
    (re.compile(r"стакан\w*"), 200.0, "стакан"),
    (re.compile(r"чашк\w*"), 250.0, "чашка"),
    (re.compile(r"кружк\w*"), 300.0, "кружка"),
    (re.compile(r"тарелк\w*"), 300.0, "тарелка"),
    (re.compile(r"ломтик\w*"), 30.0, "ломтик"),
    (re.compile(r"кусо\w*|куск\w*"), 100.0, "кусок"),
]

_PORTION_PIECES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"батончик\w*"), "батончик"),
    (re.compile(r"штук\w*|шт\.?"), "штука"),
]

_MEAL_PHRASES = ("на завтрак", "на обед", "на ужин", "на полдник", "на перекус")

_MEAL_PREFIX = re.compile(r"^\s*(?:на\s+)?(завтрак|обед|ужин|перекус|полдник)\s*[:\-–]?\s*", re.IGNORECASE)


def detect_meal(text: str) -> tuple[str | None, str]:
    """Strip a leading meal label ("обед: гречка" -> ("обед", "гречка"))."""
    match = _MEAL_PREFIX.match(text)
    if not match:
        return None, text
    meal = match.group(1).lower()
    if meal == "полдник":
        meal = "перекус"
    return meal, text[match.end():]

_VERB_WORDS = {
    "съел", "съела", "съели", "съедено", "съесть", "съест", "съел(а)",
    "ел", "ела", "ели", "поел", "поела", "поели", "поесть",
    "выпил", "выпила", "выпили", "выпить", "пил", "пила", "пили",
    "я", "сегодня",
}

# Comma between digits is a decimal separator ("1,5 кг"), not an item separator.
_SPLIT_RE = re.compile(
    r"(?<!\d)\s*,\s*(?!\d)|\s+и\s+|\s+плюс\s+|\s+а\s+также\s+|\s+ещё\s+|\s*\+\s*",
    re.IGNORECASE,
)


def _strip_verbs(text: str) -> str:
    lowered = text.lower()
    for phrase in _MEAL_PHRASES:
        lowered = lowered.replace(phrase, " ")
    kept = []
    for word in lowered.split():
        if word.strip(".,!?;:()") in _VERB_WORDS:
            continue
        kept.append(word)
    return " ".join(kept)


def _parse_item(part: str) -> FoodItem | None:
    text = re.sub(r"\s+", " ", part).strip(" ,.-")
    if not text:
        return None
    grams: float | None = None
    pieces: float | None = None
    portion_word: str | None = None
    explicit = False

    match = _AMOUNT.search(text)
    if match:
        grams = _amount_value(match.group(1), match.group(2))
        explicit = True
        text = (text[:match.start()] + " " + text[match.end():]).strip(" ,.-")

    # Bare number at the end is grams ("гречка 80"), but not a percent ("творог 5%").
    if grams is None:
        match = re.search(r"(?<!\w)(\d+(?:[.,]\d+)?)\s*$", text)
        if match and not text.rstrip().endswith("%"):
            grams = float(match.group(1).replace(",", "."))
            explicit = True
            text = (text[:match.start()] + " " + text[match.end():]).strip(" ,.-")

    # Bare number at the start is a piece count ("2 яйца"); a big one is grams ("80 гречки").
    if grams is None and pieces is None:
        match = re.match(r"\s*(\d+(?:[.,]\d+)?)(?!\s*(%|процент\w*))\s+", text)
        if match:
            number = float(match.group(1).replace(",", "."))
            if number <= 20:
                pieces = number
            else:
                grams = number
                explicit = True
            text = text[match.end():].strip(" ,.-")

    if pieces is None and grams is None:
        match = re.search(r"\b(" + "|".join(_NUMBER_WORDS) + r")\b", text)
        if match:
            pieces = _NUMBER_WORDS[match.group(1).lower()]
            text = (text[:match.start()] + " " + text[match.end():]).strip(" ,.-")

    for pattern, value, name in _PORTION_GRAMS:
        match = pattern.search(text)
        if match:
            portion_word = name
            if pieces is not None:
                grams = value * pieces
                pieces = None
            elif grams is None:
                grams = value
            text = (text[:match.start()] + " " + text[match.end():]).strip(" ,.-")
            break

    if portion_word is None:
        for pattern, name in _PORTION_PIECES:
            match = pattern.search(text)
            if match:
                portion_word = name
                if pieces is None:
                    pieces = 1.0
                text = (text[:match.start()] + " " + text[match.end():]).strip(" ,.-")
                break

    query = re.sub(r"\s+", " ", text).strip(" ,.-")
    if not query:
        return None
    return FoodItem(query=query, grams=grams, pieces=pieces, portion_word=portion_word, explicit_amount=explicit, raw=part.strip())


def parse_food_items(text: str) -> list[FoodItem]:
    """Parse a message into one FoodItem per product.

    Handles several products in one message ("2 яйца, хлеб и чай с молоком"),
    portions ("один батончик", "стакан сока", "кусок пиццы"), bare numbers
    ("гречка 80" -> 80 g), leading verbs ("съел тарелку борща") and an
    optional meal label ("обед: гречка").
    """
    meal, rest = detect_meal(text)
    cleaned = _strip_verbs(rest)
    if not cleaned.strip(" ,.-"):
        return []
    # The whole phrase may be a single product with "и" inside
    # (e.g. "кофе с молоком и сахаром") — don't split it then.
    without_amount = _AMOUNT.sub(" ", cleaned)
    scored = local_search_scored(without_amount)
    if scored and scored[0][0] >= 100:
        item = _parse_item(cleaned)
        return [replace(item, meal=meal)] if item else []
    items = []
    for part in _SPLIT_RE.split(cleaned):
        item = _parse_item(part)
        if item:
            items.append(replace(item, meal=meal))
    return items


def resolve_grams(item: FoodItem, food: Food) -> float:
    """Final grams for an item once the food is known (pieces need piece_grams)."""
    if item.explicit_amount and item.grams is not None:
        return item.grams
    if item.pieces is not None:
        return round(item.pieces * (food.piece_grams or 50.0), 1)
    if item.grams is not None:
        return item.grams
    return 100.0


_MIXED_DISH_WORDS = ("борщ", "суп", "оливье", "салат", "щи", "уха", "солянка", "харчо", "плов", "рагу", "лагман", "окрошка")


def is_mixed_dish(query: str) -> bool:
    """Soups, salads and similar dishes where only the portion size needs clarifying."""
    normalized = _normalize(query)
    if "паста с соусом" in normalized:
        return True
    return any(word.startswith(keyword) for word in normalized.split() for keyword in _MIXED_DISH_WORDS)


_CORRECTION = re.compile(
    r"не\s+(\d+(?:[.,]\d+)?)\s*(кг|килограмм\w*|грамм\w*|гр|г|мл|л|литр\w*)?\s*,?\s*а\s+(\d+(?:[.,]\d+)?)\s*(кг|килограмм\w*|грамм\w*|гр|г|мл|л|литр\w*)?",
    re.IGNORECASE,
)


def parse_correction(text: str) -> float | None:
    """Parse "не 100, а 130 грамм" -> new grams for the last entry."""
    match = _CORRECTION.search(text)
    if not match:
        return None
    return _amount_value(match.group(3), match.group(4) or "г")


def _number(nutrients: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = nutrients.get(key)
        if isinstance(value, (float, int)) and value >= 0:
            return float(value)
    return None


def _food_from_product(product: dict[str, Any], barcode: str | None = None) -> Food | None:
    nutrients = product.get("nutriments") or {}
    kcal = _number(nutrients, "energy-kcal_100g", "energy-kcal")
    if kcal is None:
        kj = _number(nutrients, "energy_100g", "energy")
        kcal = kj / 4.184 if kj is not None else None
    protein = _number(nutrients, "proteins_100g", "proteins")
    fat = _number(nutrients, "fat_100g", "fat")
    carbs = _number(nutrients, "carbohydrates_100g", "carbohydrates")
    name = product.get("product_name") or product.get("product_name_ru")
    if not name or any(value is None for value in (kcal, protein, fat, carbs)):
        return None
    brands = product.get("brands")
    full_name = f"{name} ({brands})" if brands else str(name)
    return Food(full_name[:100], round(kcal, 1), round(protein, 1), round(fat, 1), round(carbs, 1), "Open Food Facts", barcode or product.get("code"))


class FoodCatalog:
    """Open Food Facts client with retries and an on-disk response cache."""

    _DAY = 86400

    def __init__(
        self,
        user_agent: str,
        cache_path: str | Path | None = None,
        retries: int = 3,
        retry_base: float = 0.5,
        cache_size: int = 2000,
    ):
        self._client = httpx.AsyncClient(
            timeout=10.0,
            headers={"User-Agent": user_agent, "Accept": "application/json"},
        )
        self._cache_path = Path(cache_path) if cache_path else None
        self._retries = max(1, retries)
        self._retry_base = retry_base
        self._cache_size = cache_size
        self._cache: dict[str, dict] = {}
        self._load_cache()

    async def close(self) -> None:
        await self._client.aclose()

    # ------------------------------------------------------------- cache

    def _load_cache(self) -> None:
        if not self._cache_path or not self._cache_path.exists():
            return
        try:
            data = json.loads(self._cache_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._cache = data
        except (OSError, ValueError):
            self._cache = {}

    def _save_cache(self) -> None:
        if not self._cache_path:
            return
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._cache_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._cache, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self._cache_path)
        except OSError:
            pass  # cache is best-effort

    def _cache_get(self, key: str) -> str | None:
        entry = self._cache.get(key)
        if not entry:
            return None
        age = time.time() - entry.get("t", 0)
        if age > entry.get("ttl", 0):
            self._cache.pop(key, None)
            return None
        return entry.get("p")

    def _cache_set(self, key: str, payload: str, ttl: int) -> None:
        self._cache[key] = {"p": payload, "t": time.time(), "ttl": ttl}
        if len(self._cache) > self._cache_size:
            for old_key in sorted(self._cache, key=lambda k: self._cache[k].get("t", 0))[: len(self._cache) - self._cache_size]:
                self._cache.pop(old_key, None)
        self._save_cache()

    # ----------------------------------------------------------- network

    async def _get_json(self, url: str, params: dict) -> dict | None:
        for attempt in range(self._retries):
            try:
                response = await self._client.get(url, params=params)
                response.raise_for_status()
                data = response.json()
                if isinstance(data, dict):
                    return data
            except (httpx.HTTPError, ValueError, TypeError):
                pass
            if attempt + 1 < self._retries:
                await asyncio.sleep(self._retry_base * (2**attempt))
        return None

    # ------------------------------------------------------------- API

    async def search(self, query: str) -> list[Food]:
        local = local_search(query)
        online: list[Food] = []
        if query:
            key = "s:" + _normalize(query)
            payload = self._cache_get(key)
            if payload is None:
                data = await self._get_json(
                    f"{OFF_BASE}/cgi/search.pl",
                    params={
                        "search_terms": query,
                        "search_simple": 1,
                        "action": "process",
                        "json": 1,
                        "page_size": 10,
                        "fields": "product_name,product_name_ru,brands,code,nutriments",
                    },
                )
                if data is not None:
                    products = data.get("products", [])
                    payload = json.dumps(products, ensure_ascii=False)
                    # Empty results expire faster so new products appear sooner.
                    self._cache_set(key, payload, ttl=self._DAY if not products else 7 * self._DAY)
            if payload:
                try:
                    products = json.loads(payload)
                except ValueError:
                    products = []
                online = [food for product in products if (food := _food_from_product(product))]
        # Local exact matches first, then API matches. Deduplicate by normalized title.
        result: list[Food] = []
        seen: set[str] = set()
        for food in [*local, *online]:
            normalized = _normalize(food.name)
            if normalized not in seen:
                seen.add(normalized)
                result.append(food)
            if len(result) == 5:
                break
        return result

    async def barcode(self, code: str) -> Food | None:
        if not code.isdigit() or not 8 <= len(code) <= 14:
            return None
        key = "b:" + code
        payload = self._cache_get(key)
        if payload is None:
            data = await self._get_json(
                f"{OFF_BASE}/api/v2/product/{code}.json",
                params={"fields": "product_name,product_name_ru,brands,code,nutriments"},
            )
            if data is None:
                return None
            if data.get("status") == 1:
                product = data.get("product", {})
                payload = json.dumps(product, ensure_ascii=False)
                self._cache_set(key, payload, ttl=7 * self._DAY)
            else:
                payload = "null"  # negative result: don't hammer the API for unknown codes
                self._cache_set(key, payload, ttl=self._DAY)
        if payload == "null":
            return None
        try:
            product = json.loads(payload)
        except ValueError:
            return None
        return _food_from_product(product, barcode=code)


def scale_nutrients(food: Food, grams: float) -> tuple[float, float, float, float]:
    factor = grams / 100
    return tuple(round(x * factor, 1) for x in (food.kcal, food.protein, food.fat, food.carbs))

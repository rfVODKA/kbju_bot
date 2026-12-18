from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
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
    default_grams: float | None = None
    package_grams: float | None = None


@dataclass(frozen=True)
class FoodRequest:
    query: str
    grams: float | None
    amount_was_given: bool
    pieces: float | None = None


_AMOUNT = re.compile(
    r"(?<!\w)(\d+(?:[.,]\d+)?)\s*(кг|килограмм(?:а|ов)?|грамм(?:а|ов)?|гр|г|мл|л|литр(?:а|ов)?|шт(?:\.?|ук(?:а|и|ов)?)|штук(?:а|и|ов)?|штука|штуки)(?!\w)",
    re.IGNORECASE,
)
_LEADING_COUNT = re.compile(r"^\s*(\d+)\s+(.+)$")
_TRAILING_GRAMS = re.compile(r"^(.+?)\s+(\d+(?:[.,]\d+)?)\s*$")


def parse_food_request(text: str) -> FoodRequest:
    """Extract a food description, optional weight, or count of pieces."""
    grams = None
    pieces = None
    given = False
    query = text
    match = _AMOUNT.search(text)
    if match:
        quantity = float(match.group(1).replace(",", "."))
        unit = match.group(2).lower()
        if unit.startswith(("шт", "штук")) or unit in {"штука", "штуки"}:
            pieces = quantity
        else:
            grams = quantity * (1000 if unit in {"кг", "л"} or unit.startswith("килограмм") or unit.startswith("литр") else 1)
        query = (text[:match.start()] + " " + text[match.end():]).strip(" ,.-")
        given = True
    else:
        trailing_weight = _TRAILING_GRAMS.match(text)
        if trailing_weight:
            query = trailing_weight.group(1).strip()
            grams = float(trailing_weight.group(2).replace(",", "."))
            given = True
        else:
            count = _LEADING_COUNT.match(text)
            if count:
                pieces = float(count.group(1))
                query = count.group(2).strip()
                given = True
    query = re.sub(r"\s+", " ", query).strip()
    return FoodRequest(query=query, grams=grams, amount_was_given=given, pieces=pieces)


def _normalize(text: str) -> str:
    text = text.lower().replace("ё", "е")
    text = unicodedata.normalize("NFKC", text)
    return re.sub(r"[^\w%]+", " ", text).strip()


def _load_local_foods() -> list[tuple[Food, list[str]]]:
    path = Path(__file__).with_name("foods.json")
    records = json.loads(path.read_text(encoding="utf-8"))
    return [
        (
            Food(
                record["name"], record["kcal"], record["protein"], record["fat"], record["carbs"],
                "Локальный справочник", default_grams=record.get("default_grams"),
            ),
            record["aliases"],
        )
        for record in records
    ]


LOCAL_FOODS = _load_local_foods()


def local_search(query: str) -> list[Food]:
    normalized = _normalize(query)
    if not normalized:
        return []
    query_words = set(normalized.split())
    scored: list[tuple[int, Food]] = []
    for food, aliases in LOCAL_FOODS:
        normalized_food = _normalize(food.name)
        if ("варен" in normalized and ("сух" in normalized_food or "круп" in normalized_food)):
            continue
        if (("сух" in normalized or "круп" in normalized) and "варен" in normalized_food):
            continue
        candidates = [food.name, *aliases]
        score = 0
        for alias in candidates:
            value = _normalize(alias)
            if normalized == value:
                score = max(score, 100)
            elif value in normalized or normalized in value:
                score = max(score, 60 + len(value.split()))
            else:
                candidate_words = value.split()
                common = query_words.intersection(candidate_words)
                fuzzy = {
                    query_word
                    for query_word in query_words
                    if len(query_word) >= 5
                    and any(len(candidate) >= 5 and query_word[:5] == candidate[:5] for candidate in candidate_words)
                }
                score = max(score, len(common) * 10 + len(fuzzy) * 7)
        if len(query_words) > 1 and score < 10:
            continue
        if score:
            scored.append((score, food))
    scored.sort(key=lambda item: (-item[0], item[1].name))
    return [food for _, food in scored[:5]]


def _number(nutrients: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = nutrients.get(key)
        if isinstance(value, (float, int)) and value >= 0:
            return float(value)
    return None


_PACKAGE_UNIT = r"kg|кг|g|гр|г|ml|мл|l|л"


def _to_grams(amount: float, unit: str) -> float | None:
    unit = unit.lower()
    grams = amount * (1000 if unit in {"kg", "кг", "l", "л"} else 1)
    return grams if 1 <= grams <= 50000 else None


def _package_grams(product: dict[str, Any]) -> float | None:
    quantity = product.get("quantity")
    if isinstance(quantity, str):
        value = quantity.strip().lower().replace(",", ".")
        multi = re.search(rf"(\d+(?:\.\d+)?)\s*(?:x|×|х|\*)\s*(\d+(?:\.\d+)?)\s*({_PACKAGE_UNIT})\b", value, re.IGNORECASE)
        if multi:
            return _to_grams(float(multi.group(1)) * float(multi.group(2)), multi.group(3))
        single = re.search(rf"(\d+(?:\.\d+)?)\s*({_PACKAGE_UNIT})\b", value, re.IGNORECASE)
        if single:
            return _to_grams(float(single.group(1)), single.group(2))
    amount = product.get("product_quantity")
    unit = product.get("product_quantity_unit")
    if isinstance(amount, (int, float)) and isinstance(unit, str):
        return _to_grams(float(amount), unit)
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
    return Food(
        full_name[:100], round(kcal, 1), round(protein, 1), round(fat, 1), round(carbs, 1),
        "Open Food Facts", barcode or product.get("code"), package_grams=_package_grams(product),
    )


class FoodCatalog:
    def __init__(self, user_agent: str):
        self._client = httpx.AsyncClient(
            timeout=10.0,
            headers={"User-Agent": user_agent, "Accept": "application/json"},
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def search(self, query: str) -> list[Food]:
        local = local_search(query)
        online: list[Food] = []
        if query:
            try:
                response = await self._client.get(
                    f"{OFF_BASE}/cgi/search.pl",
                    params={
                        "search_terms": query,
                        "search_simple": 1,
                        "action": "process",
                        "json": 1,
                        "page_size": 10,
                        "fields": "product_name,product_name_ru,brands,code,nutriments,quantity,product_quantity,product_quantity_unit",
                    },
                )
                response.raise_for_status()
                products = response.json().get("products", [])
                online = [food for product in products if (food := _food_from_product(product))]
            except (httpx.HTTPError, ValueError, TypeError):
                pass
        # Local exact matches first, then API matches. Deduplicate by normalized title.
        result: list[Food] = []
        seen: set[str] = set()
        for food in [*local, *online]:
            key = _normalize(food.name)
            if key not in seen:
                seen.add(key)
                result.append(food)
            if len(result) == 5:
                break
        return result

    async def barcode(self, code: str) -> Food | None:
        if not code.isdigit() or not 8 <= len(code) <= 14:
            return None
        try:
            response = await self._client.get(
                f"{OFF_BASE}/api/v2/product/{code}.json",
                params={"fields": "product_name,product_name_ru,brands,code,nutriments,quantity,product_quantity,product_quantity_unit"},
            )
            response.raise_for_status()
            data = response.json()
            if data.get("status") != 1:
                return None
            return _food_from_product(data.get("product", {}), barcode=code)
        except (httpx.HTTPError, ValueError, TypeError):
            return None


def scale_nutrients(food: Food, grams: float) -> tuple[float, float, float, float]:
    factor = grams / 100
    return tuple(round(x * factor, 1) for x in (food.kcal, food.protein, food.fat, food.carbs))

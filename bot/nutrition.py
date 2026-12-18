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


@dataclass(frozen=True)
class FoodRequest:
    query: str
    grams: float
    amount_was_given: bool


_AMOUNT = re.compile(
    r"(?<!\w)(\d+(?:[.,]\d+)?)\s*(кг|килограмм(?:а|ов)?|грамм(?:а|ов)?|гр|г|мл|л|литр(?:а|ов)?)(?!\w)",
    re.IGNORECASE,
)


def parse_food_request(text: str) -> FoodRequest:
    """Extract a food description and optional metric amount (ml treated as g)."""
    amount = 100.0
    given = False
    match = _AMOUNT.search(text)
    query = text
    if match:
        quantity = float(match.group(1).replace(",", "."))
        unit = match.group(2).lower()
        amount = quantity * (1000 if unit in {"кг", "л"} or unit.startswith("килограмм") or unit.startswith("литр") else 1)
        query = (text[:match.start()] + " " + text[match.end():]).strip(" ,.-")
        given = True
    # Product descriptions are searched without case or surrounding whitespace.
    query = re.sub(r"\s+", " ", query).strip()
    return FoodRequest(query=query, grams=amount, amount_was_given=given)


def _normalize(text: str) -> str:
    text = text.lower().replace("ё", "е")
    text = unicodedata.normalize("NFKC", text)
    return re.sub(r"[^\w%]+", " ", text).strip()


def _load_local_foods() -> list[tuple[Food, list[str]]]:
    path = Path(__file__).with_name("foods.json")
    records = json.loads(path.read_text(encoding="utf-8"))
    return [
        (Food(record["name"], record["kcal"], record["protein"], record["fat"], record["carbs"], "Локальный справочник"), record["aliases"])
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
                        "fields": "product_name,product_name_ru,brands,code,nutriments",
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
                params={"fields": "product_name,product_name_ru,brands,code,nutriments"},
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

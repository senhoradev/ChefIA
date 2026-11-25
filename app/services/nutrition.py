"""Cálculo nutricional determinístico baseado na tabela TACO.

O LLM nunca calcula macros: todos os números da resposta saem daqui.
"""
import csv
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from app.schemas.recipe import IngredientNutrition, Macros, NutritionReport

_STOPWORDS = {"de", "da", "do", "das", "dos", "e", "com", "a", "o"}
MATCH_THRESHOLD = 0.6


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def tokens(text: str) -> list[str]:
    result = []
    for tok in normalize(text).split():
        if tok in _STOPWORDS:
            continue
        if len(tok) > 3 and tok.endswith("s"):
            tok = tok[:-1]
        result.append(tok)
    return result


def _to_float(value: str | float | None) -> float:
    """A TACO usa 'Tr' (traço), 'NA' e '*' em células sem valor numérico."""
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return 0.0


@dataclass(frozen=True)
class Food:
    id: int
    name: str
    category: str
    kcal: float
    protein: float
    fat: float
    carbs: float
    fiber: float
    tokens: tuple[str, ...] = field(default=(), compare=False)

    def per_100g(self) -> Macros:
        return Macros(
            calories_kcal=self.kcal,
            protein_g=self.protein,
            fat_g=self.fat,
            carbs_g=self.carbs,
            fiber_g=self.fiber,
        )


def _macros(kcal: float, protein: float, fat: float, carbs: float, fiber: float) -> Macros:
    return Macros(
        calories_kcal=round(kcal, 1),
        protein_g=round(protein, 1),
        fat_g=round(fat, 1),
        carbs_g=round(carbs, 1),
        fiber_g=round(fiber, 1),
    )


class FoodTable:
    def __init__(self, foods: list[Food]):
        self._foods = [
            Food(**{**f.__dict__, "tokens": tuple(tokens(f.name))}) for f in foods
        ]

    def __len__(self) -> int:
        return len(self._foods)

    @classmethod
    def from_csv(cls, path: Path) -> "FoodTable":
        foods = []
        with open(path, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                foods.append(
                    Food(
                        id=int(row["id"]),
                        name=row["nome"],
                        category=row["categoria"],
                        kcal=_to_float(row["energia_kcal"]),
                        protein=_to_float(row["proteina_g"]),
                        fat=_to_float(row["lipidios_g"]),
                        carbs=_to_float(row["carboidrato_g"]),
                        fiber=_to_float(row["fibra_g"]),
                    )
                )
        return cls(foods)

    def search(self, query: str, limit: int = 5) -> list[tuple[Food, float]]:
        q = tokens(query)
        if not q:
            return []
        q_set, q_text = set(q), " ".join(q)
        scored = []
        for food in self._foods:
            coverage = len(q_set & set(food.tokens)) / len(q_set)
            if coverage == 0:
                continue
            ratio = SequenceMatcher(None, q_text, " ".join(food.tokens)).ratio()
            scored.append((food, round(0.7 * coverage + 0.3 * ratio, 3)))
        scored.sort(key=lambda pair: (-pair[1], len(pair[0].name)))
        return scored[:limit]

    def match(self, name: str) -> Food | None:
        results = self.search(name, limit=1)
        if results and results[0][1] >= MATCH_THRESHOLD:
            return results[0][0]
        return None

    def calculate(self, items: list[tuple[str, float]], servings: int) -> NutritionReport:
        totals = [0.0] * 5
        details: list[IngredientNutrition] = []
        unmatched: list[str] = []

        for name, grams in items:
            food = self.match(name)
            if food is None:
                unmatched.append(name)
                details.append(IngredientNutrition(name=name, grams=grams))
                continue
            factor = grams / 100
            values = [
                food.kcal * factor,
                food.protein * factor,
                food.fat * factor,
                food.carbs * factor,
                food.fiber * factor,
            ]
            totals = [t + v for t, v in zip(totals, values)]
            details.append(
                IngredientNutrition(
                    name=name,
                    grams=grams,
                    matched_food=food.name,
                    food_id=food.id,
                    macros=_macros(*values),
                )
            )

        return NutritionReport(
            total=_macros(*totals),
            per_serving=_macros(*[t / servings for t in totals]),
            items=details,
            unmatched=unmatched,
        )

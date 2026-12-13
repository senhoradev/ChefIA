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

_STOPWORDS = {"de", "da", "do", "das", "dos", "e", "com", "a", "o", "em"}
# Como se corta ou prepara não muda qual alimento é: "alho picado" é "alho".
_PREPARATION = {
    "picado", "picada", "ralado", "ralada", "fatiado", "fatiada", "cortado", "cortada",
    "cubo", "cubos", "rodela", "rodelas", "tiras", "amassado", "amassada", "triturado",
    "triturada", "fresco", "fresca", "pequeno", "pequena", "grande", "medio", "media",
}
# O estado (cru, cozido...) ajuda a escolher a linha certa da TACO, mas pesa menos que o nome.
_STATE_ALIAS = {
    "crua": "cru", "cozida": "cozido", "assada": "assado", "grelhada": "grelhado", "frita": "frito",
}
_STATE = {"cru", "cozido", "assado", "grelhado", "frito"}
STATE_WEIGHT = 0.5
# Partes do alimento: "ovo cozido" é o ovo inteiro, a menos que o texto peça a gema ou a clara.
_PARTS = {"gema", "clara"}
UNASKED_PART_FACTOR = 0.8
WRONG_STATE_FACTOR = 0.6  # "frango frito" não pode virar "frango grelhado": as calorias mudam
MATCH_THRESHOLD = 0.6
_PAGE_HEADER = "Número do"
TYPO_MIN_LENGTH = 5  # palavras curtas não são corrigidas
TYPO_LONG_WORD = 8  # a partir daqui, aceita até 2 letras de diferença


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
        result.append(_STATE_ALIAS.get(tok, tok))
    return result


def _edit_distance(a: str, b: str) -> int:
    """Número de trocas, inserções, remoções ou letras vizinhas invertidas para chegar de `a` a `b`."""
    rows = [[max(i, j) if 0 in (i, j) else 0 for j in range(len(b) + 1)] for i in range(len(a) + 1)]
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = a[i - 1] != b[j - 1]
            rows[i][j] = min(rows[i - 1][j] + 1, rows[i][j - 1] + 1, rows[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                rows[i][j] = min(rows[i][j], rows[i - 2][j - 2] + 1)
    return rows[-1][-1]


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
        self._vocabulary = sorted({tok for f in self._foods for tok in f.tokens})

    def __len__(self) -> int:
        return len(self._foods)

    def all(self) -> list[Food]:
        return list(self._foods)

    @classmethod
    def from_csv(cls, path: Path) -> "FoodTable":
        foods = []
        category = ""
        with open(path, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                # O CSV herdou o cabeçalho de página do PDF da TACO: depois de uma quebra de página,
                # a categoria vem como "Número do". Ela continua a mesma do alimento anterior.
                if not row["categoria"].startswith(_PAGE_HEADER):
                    category = row["categoria"]
                foods.append(
                    Food(
                        id=int(row["id"]),
                        name=row["nome"],
                        category=category,
                        kcal=_to_float(row["energia_kcal"]),
                        protein=_to_float(row["proteina_g"]),
                        fat=_to_float(row["lipidios_g"]),
                        carbs=_to_float(row["carboidrato_g"]),
                        fiber=_to_float(row["fibra_g"]),
                    )
                )
        return cls(foods)

    def _fix_typos(self, words: list[str]) -> list[str]:
        """Troca uma palavra que não existe na TACO pela vizinha de 1 letra (2 nas longas): "tomat" vira "tomate"."""
        fixed = []
        for word in words:
            if len(word) >= TYPO_MIN_LENGTH and word not in self._vocabulary:
                limit = 2 if len(word) >= TYPO_LONG_WORD else 1
                near = [(_edit_distance(word, v), v) for v in self._vocabulary if abs(len(v) - len(word)) <= limit]
                near = [pair for pair in near if pair[0] <= limit]
                if near:
                    word = min(near)[1]
            fixed.append(word)
        return fixed

    def suggest(self, query: str, limit: int = 5) -> list[tuple[Food, float]]:
        """Como `search`, mas perdoa erro de digitação. Só serve para sugerir: quem confirma é o usuário."""
        return self.search(" ".join(self._fix_typos(tokens(query))), limit)

    def search(self, query: str, limit: int = 5) -> list[tuple[Food, float]]:
        q = [tok for tok in tokens(query) if tok not in _PREPARATION]
        if not q:
            return []
        q_set, q_text = set(q), " ".join(q)
        weight = {tok: STATE_WEIGHT if tok in _STATE else 1.0 for tok in q_set}
        total = sum(weight.values())
        scored = []
        for food in self._foods:
            coverage = sum(weight[tok] for tok in q_set & set(food.tokens)) / total
            if coverage == 0:
                continue
            if _PARTS & set(food.tokens) and not q_set & _PARTS:
                coverage *= UNASKED_PART_FACTOR
            food_states = _STATE & set(food.tokens)
            if q_set & _STATE and food_states and not q_set & food_states:
                coverage *= WRONG_STATE_FACTOR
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

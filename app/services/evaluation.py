"""Avaliação de qualidade de uma receita gerada.

Cinco métricas são determinísticas: calculadas pelo código a partir da resposta, sem chamar
nenhum modelo. Medem se o LLM (ou o mock) respeitou a meta, a tabela TACO e as faixas do
equipamento. A sexta (sustentação) usa um modelo NLI local para ver se os motivos das
substituições se apoiam nas linhas da TACO.
"""

import re
from collections.abc import Sequence

from app.schemas.recipe import (
    DraftStep,
    Equipment,
    EvaluationReport,
    MetricResult,
    RecipeResponse,
    RecipeStep,
)
from app.services.equipment import EquipmentCatalog
from app.services.knowledge import comparison_text, food_document
from app.services.nli import NLIModel
from app.services.nutrition import FoodTable

OVEN_TEMPERATURE = re.compile(r"(\d{2,3})\s*°\s*C")
MIN_TEMPERATURE_TO_CHECK = 100  # abaixo disso é temperatura de segurança (ex.: 74 °C no centro)
TACO_COVERAGE_MIN = 0.8
MIN_STEPS = 3
MAX_STEP_CHARS = 240  # passo curto o bastante para ser ouvido durante o preparo

WEIGHTS = {
    "protein_goal": 0.35,
    "calorie_goal": 0.15,
    "taco_coverage": 0.20,
    "equipment_times": 0.20,
    "structure": 0.10,
    "grounding": 0.15,
}


def equipment_issues(
    steps: Sequence[DraftStep | RecipeStep], equipment: Equipment, catalog: EquipmentCatalog
) -> list[str]:
    """Problemas dos passos em relação às faixas do manual do equipamento."""
    issues: list[str] = []
    low, high = catalog.time_bounds(equipment)
    timed = [s.minutes for s in steps if s.minutes]
    if timed and not low <= max(timed) <= high:
        issues.append(
            f"o passo principal leva {max(timed)} min e a faixa do equipamento é {low}-{high} min"
        )
    bounds = catalog.temperature_bounds(equipment)
    if bounds:
        for step in steps:
            for match in OVEN_TEMPERATURE.finditer(step.text):
                temperature = int(match.group(1))
                if temperature >= MIN_TEMPERATURE_TO_CHECK and not bounds[0] <= temperature <= bounds[1]:
                    issue = (
                        f"{temperature} °C está fora da faixa de {bounds[0]}-{bounds[1]} °C do equipamento"
                    )
                    if issue not in issues:
                        issues.append(issue)
    return issues


def _clip(value: float) -> float:
    return round(max(0.0, min(1.0, value)), 3)


def grounding_metric(recipe: RecipeResponse, foods: FoodTable, nli: NLIModel) -> MetricResult | None:
    """Sustentação (NLI): cada motivo de substituição contra as linhas da TACO dos dois alimentos."""
    claims = []
    for sub in recipe.substitutions:
        original, replacement = foods.match(sub.original), foods.match(sub.replacement)
        if original and replacement:
            premise = comparison_text(original, replacement)
        else:  # só um dos dois está na TACO: a premissa é a linha dele
            premise = " ".join(food_document(food) for food in (original, replacement) if food)
        if premise and sub.reason.strip():
            claims.append((premise, sub.reason))
    if not claims:  # sem substituição com alimentos da TACO: nada para conferir
        return None
    labels = [nli.predict(premise, hypothesis).label for premise, hypothesis in claims]
    supported = labels.count("entailment")
    contradicted = labels.count("contradiction")
    return MetricResult(
        name="grounding",
        score=_clip(supported / len(labels)),
        passed=contradicted == 0,
        detail=(
            f"{supported} de {len(labels)} motivos sustentados pela TACO, "
            f"{contradicted} contradito(s), {len(labels) - supported - contradicted} sem relação"
        ),
    )


def evaluate_recipe(
    recipe: RecipeResponse, catalog: EquipmentCatalog, grounding: MetricResult | None = None
) -> EvaluationReport:
    per = recipe.nutrition.per_serving
    check = recipe.goal_check
    metrics: list[MetricResult] = []

    protein_target = per.protein_g - check.protein_delta_g
    metrics.append(
        MetricResult(
            name="protein_goal",
            score=_clip(per.protein_g / protein_target) if protein_target > 0 else 1.0,
            passed=check.protein_ok,
            detail=f"{per.protein_g:g} g de {protein_target:g} g por porção",
        )
    )

    if check.calories_ok is not None:
        calories_target = per.calories_kcal - check.calories_delta_kcal
        metrics.append(
            MetricResult(
                name="calorie_goal",
                score=_clip(1 - abs(check.calories_delta_kcal) / calories_target),
                passed=check.calories_ok,
                detail=f"{per.calories_kcal:g} kcal de {calories_target:g} kcal por porção",
            )
        )

    items = recipe.nutrition.items
    matched = sum(1 for item in items if item.macros is not None)
    coverage = matched / len(items) if items else 0.0
    metrics.append(
        MetricResult(
            name="taco_coverage",
            score=_clip(coverage),
            passed=coverage >= TACO_COVERAGE_MIN,
            detail=f"{matched} de {len(items)} ingredientes encontrados na TACO",
        )
    )

    issues = equipment_issues(recipe.steps, recipe.equipment, catalog)
    if not any(step.minutes for step in recipe.steps):
        metrics.append(
            MetricResult(
                name="equipment_times", score=0.0, passed=False, detail="nenhum passo informa tempo"
            )
        )
    else:
        metrics.append(
            MetricResult(
                name="equipment_times",
                score=_clip(1 - 0.5 * len(issues)),
                passed=not issues,
                detail="; ".join(issues) if issues else "tempos e temperaturas dentro das faixas do manual",
            )
        )

    structure_checks = {
        f"pelo menos {MIN_STEPS} passos": len(recipe.steps) >= MIN_STEPS,
        f"passos com até {MAX_STEP_CHARS} caracteres": all(
            len(step.text) <= MAX_STEP_CHARS for step in recipe.steps
        ),
        "tem ingredientes": bool(recipe.ingredients),
    }
    failed = [name for name, ok in structure_checks.items() if not ok]
    metrics.append(
        MetricResult(
            name="structure",
            score=_clip(1 - len(failed) / len(structure_checks)),
            passed=not failed,
            detail="falhou em: " + ", ".join(failed) if failed else "estrutura completa",
        )
    )

    if grounding:
        metrics.append(grounding)

    total_weight = sum(WEIGHTS[m.name] for m in metrics)
    overall = sum(WEIGHTS[m.name] * m.score for m in metrics) / total_weight
    return EvaluationReport(
        recipe_id=recipe.id,
        overall_score=_clip(overall),
        passed=all(m.passed for m in metrics),
        metrics=metrics,
    )

"""Suíte de avaliação offline: roda casos fixos pelo motor e agrega as métricas.

Serve para comparar provedores (mock, Gemini) ou versões do prompt com os mesmos pedidos.
As notas vêm de `evaluate_recipe`, ou seja, do código, não de outro modelo.
"""

import json
from pathlib import Path
from statistics import mean

from app.schemas.recipe import AdaptRequest
from app.services.evaluation import evaluate_recipe
from app.services.llm import LLMError
from app.services.recipe_engine import OutOfScope, RecipeEngine


def load_cases(path: Path) -> list[dict]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _rate(values: list[bool]) -> float:
    return sum(values) / len(values) if values else 0.0


def run_suite(engine: RecipeEngine, cases: list[dict]) -> dict:
    rows: list[dict] = []
    for case in cases:
        request = AdaptRequest.model_validate(case["request"])
        try:
            recipe = engine.adapt(request)
        except (LLMError, OutOfScope) as exc:
            rows.append({"id": case["id"], "error": str(exc)})
            continue
        report = evaluate_recipe(recipe, engine.equipment)
        per = recipe.nutrition.per_serving
        rows.append(
            {
                "id": case["id"],
                "equipment": request.equipment.value,
                "protein": per.protein_g,
                "protein_goal": request.goal.protein_g_per_serving,
                "calories": per.calories_kcal,
                "score": report.overall_score,
                "passed": report.passed,
                "metrics": {m.name: m.passed for m in report.metrics},
                "seconds": round(recipe.timings.total_ms / 1000, 2),
                "llm_calls": recipe.timings.llm_calls,
            }
        )

    done = [r for r in rows if "error" not in r]
    names = sorted({name for r in done for name in r["metrics"]})
    return {
        "provider": engine.llm.name,
        "model": getattr(engine.llm, "_model", None),
        "cases": len(rows),
        "evaluated": len(done),
        "errors": len(rows) - len(done),
        "pass_rate": _rate([r["passed"] for r in done]),
        "mean_score": round(mean(r["score"] for r in done), 3) if done else 0.0,
        "mean_protein_error_pct": (
            round(mean(abs(r["protein"] - r["protein_goal"]) / r["protein_goal"] * 100 for r in done), 1)
            if done
            else 0.0
        ),
        "metric_pass_rate": {
            name: _rate([r["metrics"][name] for r in done if name in r["metrics"]]) for name in names
        },
        "mean_seconds": round(mean(r["seconds"] for r in done), 2) if done else 0.0,
        "max_seconds": max((r["seconds"] for r in done), default=0.0),
        "llm_calls": sum(r["llm_calls"] for r in done),
        "rows": rows,
    }


def format_report(summary: dict) -> str:
    lines = [
        "ChefIA evaluation report",
        f"provider: {summary['provider']}" + (f" ({summary['model']})" if summary["model"] else ""),
        f"cases: {summary['cases']} | evaluated: {summary['evaluated']} | errors: {summary['errors']}",
        f"pass rate: {summary['pass_rate']:.0%} | mean score: {summary['mean_score']:.2f} "
        f"| mean protein error: {summary['mean_protein_error_pct']}%",
        f"time per request: mean {summary['mean_seconds']:g} s | max {summary['max_seconds']:g} s "
        f"| model calls: {summary['llm_calls']}",
        "",
        "pass rate per metric",
    ]
    lines += [f"  {name:<16} {rate:.0%}" for name, rate in summary["metric_pass_rate"].items()]
    lines += [
        "",
        f"{'case':<36}{'equipment':<17}{'protein':<12}{'kcal':<8}{'score':<7}{'time s':<8}result  failed",
    ]
    for row in summary["rows"]:
        if "error" in row:
            lines.append(f"{row['id']:<36}ERROR: {row['error']}")
            continue
        failed = ", ".join(name for name, ok in row["metrics"].items() if not ok) or "-"
        protein = f"{row['protein']:g}/{row['protein_goal']:g}"
        lines.append(
            f"{row['id']:<36}{row['equipment']:<17}{protein:<12}{row['calories']:<8g}"
            f"{row['score']:<7.2f}{row['seconds']:<8g}{'pass' if row['passed'] else 'fail':<8}{failed}"
        )
    return "\n".join(lines) + "\n"

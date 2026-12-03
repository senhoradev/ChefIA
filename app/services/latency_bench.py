"""Medição de latência: roda casos fixos pelo motor e resume os tempos de cada etapa.

Os tempos vêm do campo `timings` de cada receita, medido dentro do motor. Com o mock o modelo
responde em microssegundos; `SlowLLM` acrescenta uma espera fixa para simular um modelo real e
mostrar o efeito do cache e do limite de tempo da correção.
"""

import math
import time
from statistics import mean

from app.schemas.recipe import AdaptRequest, RecipeDraft
from app.services.llm import RecipeContext
from app.services.recipe_engine import RecipeEngine


class SlowLLM:
    """Envolve um cliente de modelo e espera `delay_s` antes de cada resposta."""

    def __init__(self, inner, delay_s: float):
        self.inner = inner
        self.delay_s = delay_s
        self.name = inner.name

    def generate_recipe(self, ctx: RecipeContext) -> RecipeDraft:
        time.sleep(self.delay_s)
        return self.inner.generate_recipe(ctx)


def percentile(values: list[float], p: float) -> float:
    """Percentil pelo método do posto mais próximo (bom para amostras pequenas)."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def run_latency(engine: RecipeEngine, cases: list[dict], passes: int = 2) -> dict:
    rows = []
    for number in range(1, passes + 1):
        for case in cases:
            recipe = engine.adapt(AdaptRequest.model_validate(case["request"]))
            rows.append({"pass": number, "id": case["id"], **recipe.timings.model_dump()})

    summaries = []
    for number in range(1, passes + 1):
        run = [r for r in rows if r["pass"] == number]
        totals = [r["total_ms"] for r in run]
        summaries.append(
            {
                "pass": number,
                "requests": len(run),
                "p50_ms": round(percentile(totals, 50), 1),
                "p95_ms": round(percentile(totals, 95), 1),
                "max_ms": round(max(totals), 1),
                "mean_taco_ms": round(mean(r["taco_ms"] for r in run), 1),
                "llm_calls": sum(r["llm_calls"] for r in run),
                "cache_hits": sum(r["cache_hits"] for r in run),
                "corrections_skipped": sum(r["correction_skipped"] for r in run),
            }
        )
    return {
        "provider": engine.llm.name,
        "budget_s": engine.correction_budget_s,
        "cache_size": engine.cache_size,
        "passes": summaries,
        "rows": rows,
    }


def format_latency(summary: dict, title: str = "ChefIA latency report") -> str:
    budget = "off" if summary["budget_s"] is None else f"{summary['budget_s']:g} s"
    lines = [
        title,
        f"provider: {summary['provider']} | correction budget: {budget} | cache size: {summary['cache_size']}",
        "",
        f"{'pass':<6}{'requests':<10}{'p50 ms':<10}{'p95 ms':<10}{'max ms':<10}{'TACO ms':<9}"
        f"{'model calls':<13}{'cache hits':<12}corrections skipped",
    ]
    for p in summary["passes"]:
        lines.append(
            f"{p['pass']:<6}{p['requests']:<10}{p['p50_ms']:<10g}{p['p95_ms']:<10g}{p['max_ms']:<10g}"
            f"{p['mean_taco_ms']:<9g}{p['llm_calls']:<13}{p['cache_hits']:<12}{p['corrections_skipped']}"
        )
    lines += ["", f"{'pass':<6}{'case':<36}{'total ms':<10}{'model ms':<10}{'calls':<7}{'cache':<7}skipped"]
    for r in summary["rows"]:
        lines.append(
            f"{r['pass']:<6}{r['id']:<36}{r['total_ms']:<10g}{r['llm_ms']:<10g}{r['llm_calls']:<7}"
            f"{r['cache_hits']:<7}{'yes' if r['correction_skipped'] else 'no'}"
        )
    return "\n".join(lines) + "\n"

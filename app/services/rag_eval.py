"""Suíte de casos: decisão (responder ou recusar), BERTScore e sustentação (NLI).

Tipos de caso (campo "category" em app/data/rag_cases.json):
- domain: pedido de receita válido, com uma resposta de referência escrita à mão;
- no_answer: pedido de receita com ingrediente que não está na TACO (a base não tem a resposta);
- out_of_domain: texto fora do assunto, que a guarda de domínio deve barrar.

BERTScore compara o texto gerado com a referência usando os vetores de um modelo BERT
multilíngue: 1 seria o mesmo sentido palavra a palavra. Serve para comparar versões
(outro prompt, outro modelo), não como nota absoluta de qualidade.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from time import perf_counter

from app.schemas.recipe import AdaptRequest, RecipeResponse
from app.services.llm import LLMError
from app.services.recipe_engine import OutOfScope, RecipeEngine

CATEGORIES = {
    "domain": "no domínio, com resposta na base",
    "no_answer": "no domínio, sem resposta na base",
    "out_of_domain": "fora do domínio",
}


@dataclass
class CaseResult:
    id: str
    category: str
    expected: str  # "answer" ou "refuse"
    outcome: str  # "answer", "refuse" ou "error"
    layer: str | None = None  # quem recusou: bert, gemini ou taco
    seconds: float = 0.0
    answer: str = ""
    reference: str = ""
    bertscore: float | None = None
    grounding: float | None = None
    detail: str = ""

    @property
    def correct(self) -> bool:
        return self.outcome == self.expected


def load_cases(path: Path) -> list[dict]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def answer_text(recipe: RecipeResponse) -> str:
    """A resposta em texto corrido, no mesmo formato das referências."""
    parts = [recipe.title + "."]
    parts += [f"Troque {s.original} por {s.replacement}: {s.reason}" for s in recipe.substitutions]
    parts += [step.text for step in recipe.steps]
    return " ".join(parts)


def run_case(engine: RecipeEngine, case: dict) -> CaseResult:
    result = CaseResult(
        id=case["id"],
        category=case["category"],
        expected=case["expected"],
        outcome="answer",
        reference=case.get("reference", ""),
    )
    start = perf_counter()
    try:
        recipe = engine.adapt(AdaptRequest.model_validate(case["request"]))
        if case.get("instruction"):  # caso de conversa: o pedido avaliado é o ajuste
            recipe = engine.refine(recipe.id, case["instruction"])
        result.answer = answer_text(recipe)
        grounding = next((m for m in engine.evaluate(recipe.id).metrics if m.name == "grounding"), None)
        result.grounding = grounding.score if grounding else None
    except OutOfScope as exc:
        result.outcome, result.layer, result.detail = "refuse", exc.layer, str(exc)
    except LLMError as exc:
        result.outcome, result.detail = "error", str(exc)
    result.seconds = round(perf_counter() - start, 2)
    return result


def bertscore_f1(candidates: list[str], references: list[str]) -> list[float]:
    """F1 do BERTScore com o BERT multilíngue (baixado na primeira execução)."""
    from bert_score import score

    _, _, f1 = score(candidates, references, lang="pt", verbose=False)
    return [round(float(value), 4) for value in f1]


def run_suite(engine: RecipeEngine, cases: list[dict], scorer=bertscore_f1) -> list[CaseResult]:
    results = [run_case(engine, case) for case in cases]
    scored = [r for r in results if r.outcome == "answer" and r.reference]
    if scored:
        for result, value in zip(scored, scorer([r.answer for r in scored], [r.reference for r in scored])):
            result.bertscore = value
    return results


def _avg(values: list[float]) -> str:
    return f"{mean(values):.3f}" if values else "-"


def format_report(results: list[CaseResult], provider: str) -> str:
    lines = [
        "ChefIA: suíte de casos (guarda de domínio, base TACO no ChromaDB, BERTScore e NLI)",
        f"provedor do modelo: {provider} | casos: {len(results)}",
        "",
        "acertos por tipo de caso (o sistema respondeu quando devia e recusou quando devia)",
    ]
    for key, label in CATEGORIES.items():
        group = [r for r in results if r.category == key]
        if group:
            hits = sum(r.correct for r in group)
            lines.append(f"  {label:34} {hits}/{len(group)}")
        else:
            lines.append(f"  {label:34} sem casos")
    hits = sum(r.correct for r in results)
    lines.append(f"  {'total':34} {hits}/{len(results)}")

    refused = [r for r in results if r.outcome == "refuse"]
    layers = {layer: sum(1 for r in refused if r.layer == layer) for layer in ("bert", "gemini", "taco")}
    lines += [
        "",
        f"recusas por camada: bert {layers['bert']} | gemini {layers['gemini']} | taco {layers['taco']}",
        f"BERTScore F1 médio (respostas com referência): {_avg([r.bertscore for r in results if r.bertscore is not None])}",
        f"sustentação NLI média (substituições sustentadas pela TACO): "
        f"{_avg([r.grounding for r in results if r.grounding is not None])}",
        f"tempo médio por caso: {_avg([r.seconds for r in results])} s",
        "",
        f"{'caso':26} {'tipo':14} {'esperado':9} {'obtido':8} {'camada':7} {'bertscore':10} {'nli':6} {'tempo s':8} ok",
    ]
    for r in results:
        lines.append(
            f"{r.id:26} {r.category:14} {r.expected:9} {r.outcome:8} {r.layer or '-':7} "
            f"{r.bertscore if r.bertscore is not None else '-':<10} "
            f"{r.grounding if r.grounding is not None else '-':<6} {r.seconds:<8} {'sim' if r.correct else 'NÃO'}"
        )
    return "\n".join(lines) + "\n"

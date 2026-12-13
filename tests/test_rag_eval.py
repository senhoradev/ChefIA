"""Suíte de casos: decisões, BERTScore (falso aqui) e os casos do arquivo real."""
import sys
import types

import pytest

from app.config import BASE_DIR, Settings
from app.dependencies import get_engine
from app.services import rag_eval
from app.services.guard import DomainGuard
from app.services.knowledge import ChromaKnowledgeBase
from app.services.llm import LLMError
from app.services.nli import TransformersNLI
from app.services.nutrition import FoodTable
from app.services.rag_eval import CATEGORIES, answer_text, format_report, load_cases, run_case, run_suite
from app.services.recipe_engine import RecipeEngine
from app.services.tts import MockTTSClient
from tests.fakes import FakeJudge, FakeKnowledge, FakeNLI, near

CASES = load_cases(BASE_DIR / "data" / "rag_cases.json")


@pytest.fixture
def suite_engine(foods, equipment, tmp_path):
    from app.services.llm import MockLLMClient

    knowledge = FakeKnowledge([near("Frango, peito, sem pele, cru", 0.3)])
    return RecipeEngine(
        foods, equipment, MockLLMClient(), MockTTSClient(), tmp_path / "audio",
        guard=DomainGuard(knowledge, FakeJudge(), 0.85), knowledge=knowledge, nli=FakeNLI(),
    )


def _case(payload, **extra):
    return {"id": "c", "category": "domain", "expected": "answer", "request": payload, **extra}


def test_answered_case_has_text_and_grounding(suite_engine, adapt_payload):
    result = run_case(suite_engine, _case(adapt_payload, reference="ref"))
    assert result.outcome == "answer" and result.correct
    assert result.answer.startswith("Strogonoff de frango hiperproteico.")
    assert "Troque creme de leite por iogurte natural desnatado:" in result.answer
    assert result.grounding == 1.0


def test_refused_case_records_the_layer(suite_engine, adapt_payload):
    adapt_payload["recipe_text"] = "Me conte uma piada"
    result = run_case(suite_engine, _case(adapt_payload, category="out_of_domain", expected="refuse"))
    assert (result.outcome, result.layer, result.correct) == ("refuse", "gemini", True)


def test_case_with_an_instruction_evaluates_the_adjustment(suite_engine, adapt_payload):
    result = run_case(suite_engine, _case(adapt_payload, instruction="imposto de renda"))
    assert (result.outcome, result.layer, result.correct) == ("refuse", "gemini", False)


def test_model_error_is_reported_as_error(suite_engine, adapt_payload, monkeypatch):
    def broken(ctx):
        raise LLMError("fora do ar")

    monkeypatch.setattr(suite_engine.llm, "generate_recipe", broken)
    result = run_case(suite_engine, _case(adapt_payload))
    assert (result.outcome, result.detail) == ("error", "fora do ar")


def test_engine_without_nli_leaves_grounding_empty(engine, adapt_payload):
    assert run_case(engine, _case(adapt_payload)).grounding is None


def test_suite_scores_only_answered_cases_with_a_reference(suite_engine, adapt_payload):
    off = dict(adapt_payload, recipe_text="Conte uma piada")
    cases = [
        _case(adapt_payload, id="a", reference="referência"),
        _case(adapt_payload, id="b"),
        _case(off, id="c", category="out_of_domain", expected="refuse"),
    ]
    seen = []

    def scorer(candidates, references):
        seen.append(references)
        return [0.8] * len(candidates)

    results = run_suite(suite_engine, cases, scorer)
    assert [r.bertscore for r in results] == [0.8, None, None]
    assert seen == [["referência"]]


def test_report_lists_categories_layers_and_averages(suite_engine, adapt_payload):
    off = dict(adapt_payload, recipe_text="Conte uma piada")
    results = run_suite(
        suite_engine,
        [_case(adapt_payload, reference="r"), _case(off, id="x", category="out_of_domain", expected="refuse")],
        lambda c, r: [0.75] * len(c),
    )
    report = format_report(results, "mock")
    assert "provedor do modelo: mock | casos: 2" in report
    assert "fora do domínio                    1/1" in report
    assert "no domínio, sem resposta na base   sem casos" in report
    assert "recusas por camada: bert 0 | gemini 1 | taco 0" in report
    assert "BERTScore F1 médio (respostas com referência): 0.750" in report


def test_empty_report_does_not_break():
    assert "BERTScore F1 médio (respostas com referência): -" in format_report([], "mock")


def test_bertscore_uses_the_portuguese_model(monkeypatch):
    calls = []

    def score(candidates, references, lang, verbose):
        calls.append(lang)
        return None, None, [0.81234, 0.5]

    monkeypatch.setitem(sys.modules, "bert_score", types.SimpleNamespace(score=score))
    assert rag_eval.bertscore_f1(["a", "b"], ["c", "d"]) == [0.8123, 0.5]
    assert calls == ["pt"]


def test_answer_text_joins_title_substitutions_and_steps(engine, adapt_payload):
    from app.schemas.recipe import AdaptRequest

    recipe = engine.adapt(AdaptRequest(**adapt_payload))
    text = answer_text(recipe)
    assert text.count(".") >= len(recipe.steps) and recipe.steps[-1].text in text


# ---------- o arquivo de casos ----------


def test_case_file_has_the_planned_mix():
    counts = {key: sum(1 for c in CASES if c["category"] == key) for key in CATEGORIES}
    assert counts == {"domain": 14, "no_answer": 6, "out_of_domain": 6}
    assert len(CASES) == sum(counts.values())
    assert all(c["expected"] == ("answer" if c["category"] == "domain" else "refuse") for c in CASES)
    assert all(c.get("reference") for c in CASES if c["category"] == "domain")
    assert len({c["id"] for c in CASES}) == len(CASES)


def test_no_answer_cases_are_exactly_the_ones_with_a_food_outside_taco(settings):
    table = FoodTable.from_csv(settings.taco_path)
    for case in CASES:
        missing = [i["name"] for i in case["request"]["ingredients"] if table.match(i["name"]) is None]
        assert bool(missing) == (case["category"] == "no_answer"), case["id"]


def test_no_answer_cases_are_refused_by_taco_with_the_real_table(real_engine):
    for case in [c for c in CASES if c["category"] == "no_answer"]:
        result = run_case(real_engine, case)
        assert (result.outcome, result.layer) == ("refuse", "taco"), case["id"]


# ---------- montagem a partir do .env ----------


def _engine_from(monkeypatch, tmp_path, **values) -> RecipeEngine:
    settings = Settings(_env_file=None, audio_dir=tmp_path / "audio", chroma_dir=tmp_path / "chroma", **values)
    monkeypatch.setattr("app.dependencies.get_settings", lambda: settings)
    return get_engine.__wrapped__()


def test_default_engine_has_knowledge_guard_with_judge_and_nli(monkeypatch, tmp_path):
    engine = _engine_from(monkeypatch, tmp_path)
    assert isinstance(engine.knowledge, ChromaKnowledgeBase) and engine.knowledge._collection is None
    assert engine.guard.judge is engine.llm and engine.guard.max_distance == 0.85
    assert isinstance(engine.nli, TransformersNLI) and engine.nli._pipe is None


def test_each_piece_can_be_turned_off(monkeypatch, tmp_path):
    engine = _engine_from(monkeypatch, tmp_path, knowledge_provider="off", nli_provider="off")
    assert (engine.knowledge, engine.guard, engine.nli) == (None, None, None)
    engine = _engine_from(monkeypatch, tmp_path, domain_llm_check=False)
    assert engine.guard.judge is None


def test_knowledge_factory_builds_the_sentence_embedding(monkeypatch, tmp_path):
    built = []
    monkeypatch.setattr("app.dependencies.sentence_embedding", lambda name: built.append(name) or "ef")
    engine = _engine_from(monkeypatch, tmp_path, embedding_model="modelo-y")
    assert engine.knowledge._embedding_factory() == "ef" and built == ["modelo-y"]

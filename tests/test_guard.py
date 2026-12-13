"""Guarda de domínio (camadas BERT e Gemini), contexto do ChromaDB no prompt e métrica NLI."""
import pytest

from app.services import guard as guard_module
from app.services.evaluation import evaluate_recipe, grounding_metric
from app.services.guard import REFUSAL, DomainGuard
from app.services.llm import MockLLMClient, build_prompt, domain_prompt
from app.services.nli import NLIResult, TransformersNLI
from app.services.recipe_engine import OutOfScope, RecipeEngine
from app.services.tts import MockTTSClient
from tests.fakes import FakeJudge, FakeKnowledge, FakeNLI, near


def _guard(distance=0.3, judge=None, max_distance=0.85):
    return DomainGuard(FakeKnowledge([near("Frango", distance)]), judge, max_distance)


# ---------- camadas da guarda ----------


def test_layer_1_refuses_text_far_from_every_food():
    result = _guard(distance=0.95).check("como configurar um roteador")
    assert (result.allowed, result.layer, result.nearest) == (False, "bert", "Frango")


def test_layer_1_refuses_when_the_base_returns_nothing():
    result = DomainGuard(FakeKnowledge([]), None, 0.85).check("qualquer coisa")
    assert (result.allowed, result.layer, result.distance) == (False, "bert", None)


def test_layer_2_refuses_what_layer_1_let_through():
    result = _guard(judge=FakeJudge()).check("me conte uma piada")
    assert (result.allowed, result.layer) == (False, "gemini")


def test_text_close_to_food_and_approved_by_the_judge_passes():
    result = _guard(judge=FakeJudge()).check("strogonoff de frango")
    assert result.allowed and result.layer is None and result.distance == 0.3
    assert result.elapsed_ms >= 0


def test_layer_2_is_skipped_when_layer_1_already_refused():
    judge = FakeJudge()
    _guard(distance=0.99, judge=judge).check("roteador")
    assert judge.calls == []


def test_judge_answers_are_cached_ignoring_case_and_spaces():
    judge = FakeJudge()
    guard = _guard(judge=judge)
    guard.check("Strogonoff de frango")
    guard.check("  strogonoff   DE frango ")
    assert len(judge.calls) == 1


def test_judge_cache_keeps_only_the_most_recent_texts(monkeypatch):
    monkeypatch.setattr(guard_module, "CACHE_SIZE", 1)
    judge = FakeJudge()
    guard = _guard(judge=judge)
    for text in ("frango", "cebola", "frango"):
        guard.check(text)
    assert judge.calls == ["frango", "cebola", "frango"]


# ---------- guarda dentro do motor e da API ----------


@pytest.fixture
def guarded(foods, equipment, tmp_path):
    knowledge = FakeKnowledge([near("Frango, peito, sem pele, cru", 0.3), near("Peixe", 0.7, food_id=9)])
    llm = MockLLMClient()
    return RecipeEngine(
        foods, equipment, llm, MockTTSClient(), tmp_path / "audio",
        guard=DomainGuard(knowledge, FakeJudge(), 0.85), knowledge=knowledge,
        nli=FakeNLI(), context_max_distance=0.6,
    )


def test_off_topic_recipe_text_is_refused_before_the_model(guarded, adapt_payload):
    adapt_payload["recipe_text"] = "Me ajude com meu imposto de renda"
    from app.schemas.recipe import AdaptRequest

    with pytest.raises(OutOfScope) as error:
        guarded.adapt(AdaptRequest(**adapt_payload))
    assert error.value.layer == "gemini" and str(error.value) == REFUSAL


def test_api_returns_the_layer_that_refused(guarded, adapt_payload):
    from fastapi.testclient import TestClient

    from app.dependencies import get_engine
    from app.main import app

    app.dependency_overrides[get_engine] = lambda: guarded
    try:
        adapt_payload["recipe_text"] = "Conte uma piada"
        body = TestClient(app).post("/recipes/adapt", json=adapt_payload).json()
    finally:
        app.dependency_overrides.clear()
    assert body == {"detail": REFUSAL, "unmatched": [], "layer": "gemini"}


def test_refine_checks_the_new_instruction_not_the_old_text(guarded, adapt_payload):
    from app.schemas.recipe import AdaptRequest

    recipe = guarded.adapt(AdaptRequest(**adapt_payload))
    with pytest.raises(OutOfScope):
        guarded.refine(recipe.id, "me conte uma piada")
    assert guarded.refine(recipe.id, "mais proteína").parent_id == recipe.id
    assert guarded.guard.judge.calls[-1] == "mais proteína"


def test_context_keeps_only_close_foods_and_goes_into_the_prompt(guarded, adapt_payload):
    from app.schemas.recipe import AdaptRequest

    recipe = guarded.adapt(AdaptRequest(**adapt_payload))
    assert recipe.context == ["Frango, peito, sem pele, cru. Categoria: teste."]  # o peixe (0.7) ficou fora
    query = guarded.knowledge.queries[-1]
    assert query.startswith("Strogonoff de frango. peito de frango cru, cebola")
    assert recipe.timings.guard_ms >= 0 and recipe.timings.knowledge_ms >= 0


def test_prompt_has_context_conversation_and_ethics_sections(engine, adapt_payload):
    from app.schemas.recipe import AdaptRequest
    from app.services.llm import RecipeContext

    req = AdaptRequest(**adapt_payload)
    base = engine.foods.calculate([(i.name, i.grams) for i in req.ingredients], req.servings)
    ctx = RecipeContext(req, base, "Panela", "faixas", knowledge=["Frango. Categoria: Carnes."])
    prompt = build_prompt(ctx)
    assert "Restrições de domínio" in prompt and "Restrições éticas" in prompt
    assert "busca semântica no ChromaDB" in prompt and "- Frango. Categoria: Carnes." in prompt
    ctx.knowledge = []
    assert "ChromaDB" not in build_prompt(ctx)


def test_domain_prompt_asks_for_yes_or_no_in_json():
    prompt = domain_prompt("Strogonoff")
    assert '{"resposta": "sim"}' in prompt and '"""Strogonoff"""' in prompt


def test_mock_model_never_refuses_the_domain():
    assert MockLLMClient().is_in_domain("roteador") is True


# ---------- NLI ----------


def test_grounding_metric_counts_supported_and_contradicted_reasons(guarded, adapt_payload):
    from app.schemas.recipe import AdaptRequest

    recipe = guarded.adapt(AdaptRequest(**adapt_payload))  # mock troca creme de leite por iogurte
    report = guarded.evaluate(recipe.id)
    metric = next(m for m in report.metrics if m.name == "grounding")
    assert metric.passed and metric.score == 1.0
    premise = guarded.nli.calls[0][0]
    assert "tem menos gordura que creme de leite" in premise  # premissa em frases de comparação


def _recipe_with(engine, adapt_payload, substitutions):
    from app.schemas.recipe import AdaptRequest, Substitution

    recipe = engine.adapt(AdaptRequest(**adapt_payload))
    return recipe.model_copy(update={"substitutions": [Substitution(**s) for s in substitutions]})


def test_grounding_detects_a_contradicted_reason(engine, adapt_payload):
    recipe = _recipe_with(engine, adapt_payload, [
        {"original": "creme de leite", "replacement": "iogurte natural desnatado", "reason": "mais gordura"},
        {"original": "cebola", "replacement": "molho secreto", "reason": "dá sabor"},
    ])
    metric = grounding_metric(recipe, engine.foods, FakeNLI())
    assert not metric.passed and metric.score == 0.0
    assert metric.detail == "0 de 2 motivos sustentados pela TACO, 1 contradito(s), 1 sem relação"


def test_grounding_is_skipped_without_foods_from_taco(engine, adapt_payload):
    recipe = _recipe_with(engine, adapt_payload, [
        {"original": "molho secreto", "replacement": "outro molho", "reason": "menos sal"},
        {"original": "cebola", "replacement": "iogurte natural desnatado", "reason": "  "},
    ])
    assert grounding_metric(recipe, engine.foods, FakeNLI()) is None
    assert grounding_metric(recipe.model_copy(update={"substitutions": []}), engine.foods, FakeNLI()) is None


def test_grounding_weight_enters_the_overall_score(engine, adapt_payload):
    recipe = _recipe_with(engine, adapt_payload, [])
    plain = evaluate_recipe(recipe, engine.equipment)
    from app.schemas.recipe import MetricResult

    bad = MetricResult(name="grounding", score=0.0, passed=False, detail="x")
    with_nli = evaluate_recipe(recipe, engine.equipment, bad)
    assert len(with_nli.metrics) == len(plain.metrics) + 1
    assert with_nli.overall_score < plain.overall_score and not with_nli.passed


def test_engine_without_nli_has_no_grounding_metric(engine, adapt_payload):
    from app.schemas.recipe import AdaptRequest

    recipe = engine.adapt(AdaptRequest(**adapt_payload))
    assert "grounding" not in [m.name for m in engine.evaluate(recipe.id).metrics]


def test_transformers_nli_maps_labels_and_loads_the_model_once():
    loads = []

    def factory(name):
        loads.append(name)
        return lambda pair, top_k: [
            {"label": "ENTAILMENT", "score": 0.7},
            {"label": "neutral", "score": 0.2},
            {"label": "Contradiction", "score": 0.1},
        ]

    nli = TransformersNLI("modelo-nli", factory)
    first = nli.predict("p", "h")
    nli.predict("p", "h")
    assert first == NLIResult(0.7, 0.2, 0.1) and first.label == "entailment"
    assert loads == ["modelo-nli"]


def test_default_nli_pipeline_is_a_text_classifier(monkeypatch):
    import sys
    import types

    from app.services import nli

    import torch

    fake = types.SimpleNamespace(pipeline=lambda task, model, dtype: (task, model, dtype))
    monkeypatch.setitem(sys.modules, "transformers", fake)
    assert nli._default_pipeline("m") == ("text-classification", "m", torch.float32)


# ---------- camada 2 com o Gemini (SDK falso, sem rede) ----------


class _Answers:
    def __init__(self, *texts):
        self.texts = list(texts)
        self.prompts = []

    def generate_content(self, model, contents, config):
        self.prompts.append(contents)
        text = self.texts.pop(0)
        if isinstance(text, Exception):
            raise text
        return type("R", (), {"text": text})()


def _gemini(*texts):
    from app.services.llm import GeminiLLMClient

    models = _Answers(*texts)
    return GeminiLLMClient("chave", "modelo", client=type("C", (), {"models": models})()), models


def test_gemini_judge_reads_the_json_answer():
    llm, models = _gemini('{"resposta": "sim"}', '{"resposta": "não"}')
    assert llm.is_in_domain("strogonoff") is True
    assert llm.is_in_domain("roteador") is False
    assert '"""roteador"""' in models.prompts[-1]


def test_gemini_judge_error_becomes_llm_error():
    from app.services.llm import LLMError

    llm, _ = _gemini(RuntimeError("400 INVALID_ARGUMENT"))
    with pytest.raises(LLMError, match="Falha ao validar o pedido com o Gemini"):
        llm.is_in_domain("strogonoff")

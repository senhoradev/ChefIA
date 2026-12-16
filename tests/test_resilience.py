"""Retry/fallback do Gemini (cliente falso, sem rede) e correção de meta no motor."""
import pytest

from app.schemas.recipe import AdaptRequest, RecipeDraft
from app.services.llm import GeminiLLMClient, LLMError, RecipeContext


def _ctx(engine, payload) -> RecipeContext:
    req = AdaptRequest(**payload)
    base = engine.foods.calculate([(i.name, i.grams) for i in req.ingredients], req.servings)
    return RecipeContext(req, base, engine.equipment.label(req.equipment),
                         engine.equipment.as_prompt_text(req.equipment))


def _draft(grams: float) -> RecipeDraft:
    return RecipeDraft(
        title="r",
        ingredients=[{"name": "peito de frango cru", "grams": grams}],
        substitutions=[],
        steps=[{"text": "Cozinhe.", "minutes": 12}],  # dentro da faixa da panela de pressão (8-90 min)
        equipment_notes=[],
    )


# ---------- Gemini: retry e fallback ----------


class _FakeModels:
    def __init__(self, script):
        self.script = list(script)  # exceção (falha) ou None (sucesso)
        self.calls: list[str] = []

    def generate_content(self, model, contents, config):
        self.calls.append(model)
        outcome = self.script.pop(0)
        if outcome is not None:
            raise outcome
        return type("R", (), {"text": _draft(100).model_dump_json()})()


def _gemini(script, monkeypatch):
    monkeypatch.setattr("app.services.llm.time.sleep", lambda s: None)
    models = _FakeModels(script)
    client = type("C", (), {"models": models})()
    return GeminiLLMClient("chave", "modelo-a", client=client), models


def test_tenta_de_novo_apos_503(engine, adapt_payload, monkeypatch):
    llm, models = _gemini([RuntimeError("503 UNAVAILABLE"), None], monkeypatch)
    assert llm.generate_recipe(_ctx(engine, adapt_payload)).title == "r"
    assert models.calls == ["modelo-a", "modelo-a"]


def test_usa_modelo_reserva_quando_503_persiste(engine, adapt_payload, monkeypatch):
    llm, models = _gemini([RuntimeError("503 UNAVAILABLE")] * 3 + [None], monkeypatch)
    llm.generate_recipe(_ctx(engine, adapt_payload))
    assert models.calls[-1] == GeminiLLMClient.FALLBACK_MODEL


def test_nao_repete_erro_que_nao_e_de_demanda(engine, adapt_payload, monkeypatch):
    llm, models = _gemini([RuntimeError("400 INVALID_ARGUMENT")], monkeypatch)
    with pytest.raises(LLMError):
        llm.generate_recipe(_ctx(engine, adapt_payload))
    assert len(models.calls) == 1


DEADLINE = "504 DEADLINE_EXCEEDED. Deadline expired before operation could complete."


def test_504_vai_direto_para_o_modelo_reserva(engine, adapt_payload, monkeypatch):
    llm, models = _gemini([RuntimeError(DEADLINE), None], monkeypatch)
    assert llm.generate_recipe(_ctx(engine, adapt_payload)).title == "r"
    assert models.calls == ["modelo-a", GeminiLLMClient.FALLBACK_MODEL]


def test_504_nos_dois_modelos_recusa_sem_repetir(engine, adapt_payload, monkeypatch):
    llm, models = _gemini([RuntimeError(DEADLINE)] * 2, monkeypatch)
    with pytest.raises(LLMError, match="DEADLINE_EXCEEDED"):
        llm.is_in_domain("Strogonoff de frango")  # camada 2 da guarda: falha fechada
    assert models.calls == ["modelo-a", GeminiLLMClient.FALLBACK_MODEL]


def test_falha_depois_de_esgotar_as_tentativas(engine, adapt_payload, monkeypatch):
    llm, models = _gemini([RuntimeError("503 UNAVAILABLE")] * 6, monkeypatch)
    with pytest.raises(LLMError):
        llm.generate_recipe(_ctx(engine, adapt_payload))
    assert len(models.calls) == 6


# ---------- Motor: correção quando a meta não é atingida ----------


class _ScriptedLLM:
    name = "scripted"

    def __init__(self, drafts):
        self.drafts = list(drafts)
        self.feedbacks: list[str | None] = []

    def generate_recipe(self, ctx):
        self.feedbacks.append(ctx.feedback)
        return self.drafts.pop(0)


@pytest.fixture
def payload_sem_calorias(adapt_payload):
    # meta 40 g/porção, 2 porções = 80 g; frango cru tem 20 g/100 g
    adapt_payload["goal"].pop("calories_kcal_per_serving")
    return adapt_payload


def test_pede_correcao_e_fica_com_a_melhor_tentativa(engine, payload_sem_calorias):
    engine.llm = _ScriptedLLM([_draft(100), _draft(400)])
    recipe = engine.adapt(AdaptRequest(**payload_sem_calorias))
    assert engine.llm.feedbacks[0] is None
    assert "meta" in engine.llm.feedbacks[1] and "proteína" in engine.llm.feedbacks[1]
    assert recipe.nutrition.per_serving.protein_g == 40
    assert recipe.goal_check.protein_ok


def test_nao_repete_quando_a_meta_e_atingida(engine, payload_sem_calorias):
    engine.llm = _ScriptedLLM([_draft(400)])
    engine.adapt(AdaptRequest(**payload_sem_calorias))
    assert len(engine.llm.feedbacks) == 1


def test_avisa_com_numeros_se_a_correcao_nao_resolve(engine, payload_sem_calorias):
    engine.llm = _ScriptedLLM([_draft(100), _draft(100)])
    recipe = engine.adapt(AdaptRequest(**payload_sem_calorias))
    assert not recipe.goal_check.protein_ok
    assert any("10 g de 40 g" in w for w in recipe.warnings)

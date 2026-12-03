import pytest

from app.config import BASE_DIR
from app.schemas.recipe import AdaptRequest, DraftStep, RecipeDraft
from app.services.eval_suite import load_cases
from app.services.latency_bench import SlowLLM, format_latency, percentile, run_latency
from app.services.llm import GeminiLLMClient, MockLLMClient
from app.services.tts import GeminiTTSClient, MockTTSClient

CASES = load_cases(BASE_DIR / "data" / "eval_cases.json")


class _Counter(MockLLMClient):
    def __init__(self):
        self.calls = 0

    def generate_recipe(self, ctx):
        self.calls += 1
        return super().generate_recipe(ctx)


def _missed_goal_payload(adapt_payload):
    adapt_payload["goal"]["protein_g_per_serving"] = 90  # o mock não chega lá: pede correção
    return adapt_payload


# ---------- timings in the response ----------


def test_every_recipe_reports_its_timings(client, adapt_payload):
    timings = client.post("/recipes/adapt", json=adapt_payload).json()["timings"]
    assert timings["llm_calls"] == 1 and timings["cache_hits"] == 0
    assert timings["total_ms"] >= timings["taco_ms"] >= 0 and timings["llm_ms"] >= 0
    assert timings["correction_skipped"] is False


def test_a_missed_goal_costs_a_second_model_call(engine, adapt_payload):
    recipe = engine.adapt(AdaptRequest(**_missed_goal_payload(adapt_payload)))
    assert recipe.timings.llm_calls == 2


def test_every_response_has_a_server_timing_header(client):
    header = client.get("/health").headers["Server-Timing"]
    assert header.startswith("app;dur=") and float(header.split("=")[1]) >= 0


# ---------- cache of model answers ----------


def test_an_identical_request_is_answered_from_the_cache(engine, adapt_payload):
    engine.llm = counter = _Counter()
    first = engine.adapt(AdaptRequest(**adapt_payload))
    second = engine.adapt(AdaptRequest(**adapt_payload))
    assert counter.calls == 1
    assert second.timings.cache_hits == 1 and second.timings.llm_calls == 0 and second.timings.llm_ms == 0
    assert second.id != first.id and second.ingredients == first.ingredients


def test_the_cache_returns_copies(engine, adapt_payload):
    first = engine.adapt(AdaptRequest(**adapt_payload))
    first.ingredients[0].grams = 1
    second = engine.adapt(AdaptRequest(**adapt_payload))
    assert second.ingredients[0].grams == 400


def test_a_different_request_is_not_served_from_the_cache(engine, adapt_payload):
    engine.llm = counter = _Counter()
    engine.adapt(AdaptRequest(**adapt_payload))
    adapt_payload["recipe_text"] = "Frango leve"
    engine.adapt(AdaptRequest(**adapt_payload))
    assert counter.calls == 2


def test_the_cache_can_be_turned_off(engine, adapt_payload):
    engine.llm = counter = _Counter()
    engine.cache_size = 0
    engine.adapt(AdaptRequest(**adapt_payload))
    engine.adapt(AdaptRequest(**adapt_payload))
    assert counter.calls == 2


def test_the_oldest_answer_leaves_a_full_cache(engine, adapt_payload):
    engine.llm = counter = _Counter()
    engine.cache_size = 1
    engine.adapt(AdaptRequest(**adapt_payload))
    adapt_payload["recipe_text"] = "Frango leve"
    engine.adapt(AdaptRequest(**adapt_payload))
    adapt_payload["recipe_text"] = "Strogonoff de frango"
    engine.adapt(AdaptRequest(**adapt_payload))
    assert counter.calls == 3 and len(engine._draft_cache) == 1


def test_a_broken_answer_is_not_cached(engine, adapt_payload):
    class Empty:
        name = "empty"

        def generate_recipe(self, ctx):
            return RecipeDraft(title="x", ingredients=[], substitutions=[], steps=[], equipment_notes=[])

    engine.llm = Empty()
    with pytest.raises(Exception, match="sem ingredientes"):
        engine.adapt(AdaptRequest(**adapt_payload))
    assert len(engine._draft_cache) == 0


# ---------- time budget for the correction ----------


def test_the_correction_is_skipped_when_the_model_was_too_slow(engine, adapt_payload):
    engine.llm = SlowLLM(MockLLMClient(), 0.02)
    engine.correction_budget_s = 0.01
    recipe = engine.adapt(AdaptRequest(**_missed_goal_payload(adapt_payload)))
    assert recipe.timings.llm_calls == 1 and recipe.timings.correction_skipped is True
    assert any("correção automática não foi pedida" in w and "0.01 s" in w for w in recipe.warnings)


def test_the_correction_happens_inside_the_budget(engine, adapt_payload):
    engine.correction_budget_s = 60
    recipe = engine.adapt(AdaptRequest(**_missed_goal_payload(adapt_payload)))
    assert recipe.timings.llm_calls == 2 and recipe.timings.correction_skipped is False


def test_without_a_budget_the_correction_is_always_asked(engine, adapt_payload):
    engine.llm = SlowLLM(MockLLMClient(), 0.02)
    engine.correction_budget_s = None
    recipe = engine.adapt(AdaptRequest(**_missed_goal_payload(adapt_payload)))
    assert recipe.timings.llm_calls == 2


# ---------- audio is generated once ----------


def test_audio_is_not_synthesized_twice(engine, adapt_payload):
    class CountingVoice(MockTTSClient):
        calls = 0

        def synthesize(self, text):
            CountingVoice.calls += 1
            return super().synthesize(text)

    engine.tts = CountingVoice()
    recipe = engine.adapt(AdaptRequest(**adapt_payload))
    first = engine.generate_audio(recipe.id)
    second = engine.generate_audio(recipe.id)
    assert CountingVoice.calls == 1 and first == second

    (engine.audio_dir / f"{recipe.id}.wav").unlink()  # arquivo apagado: gera de novo
    engine.generate_audio(recipe.id)
    assert CountingVoice.calls == 2


# ---------- Gemini timeouts ----------


class _FakeGenai:
    def __init__(self):
        self.kwargs = None

    def Client(self, **kwargs):  # noqa: N802 (mesmo nome do SDK)
        self.kwargs = kwargs
        return object()


def test_gemini_text_client_sets_a_request_timeout(monkeypatch):
    fake = _FakeGenai()
    monkeypatch.setattr("google.genai.Client", fake.Client)
    GeminiLLMClient("chave", "modelo", timeout_s=30)
    assert fake.kwargs["http_options"].timeout == 30_000


def test_gemini_voice_client_sets_a_request_timeout(monkeypatch):
    fake = _FakeGenai()
    monkeypatch.setattr("google.genai.Client", fake.Client)
    GeminiTTSClient("chave", "modelo", "Kore", timeout_s=45)
    assert fake.kwargs["http_options"].timeout == 45_000
    assert fake.kwargs["http_options"].api_version == "v1beta"


# ---------- latency bench ----------


def test_percentile_uses_the_nearest_rank():
    values = [10.0, 20.0, 30.0, 40.0]
    assert percentile(values, 50) == 20 and percentile(values, 95) == 40 and percentile([5.0], 0) == 5


def test_slow_llm_waits_and_keeps_the_name(adapt_payload, engine):
    slow = SlowLLM(MockLLMClient(), 0.01)
    engine.llm = slow
    recipe = engine.adapt(AdaptRequest(**adapt_payload))
    assert slow.name == "mock" and recipe.timings.llm_ms >= 10


def test_second_pass_of_the_bench_is_served_by_the_cache(real_engine):
    summary = run_latency(real_engine, CASES, passes=2)
    first, second = summary["passes"]
    assert first["requests"] == second["requests"] == len(CASES)
    assert first["llm_calls"] >= len(CASES) and first["cache_hits"] == 0
    assert second["llm_calls"] == 0 and second["cache_hits"] == first["llm_calls"]


def test_latency_report_has_the_summary_and_every_case(real_engine):
    real_engine.correction_budget_s = None
    text = format_latency(run_latency(real_engine, CASES, passes=1), "titulo")
    assert text.startswith("titulo") and "correction budget: off" in text
    assert all(case["id"] in text for case in CASES) and "p95 ms" in text


def test_latency_report_shows_the_budget(real_engine):
    text = format_latency(run_latency(real_engine, CASES[:1], passes=1))
    assert "correction budget: 25 s" in text and "cache size: 64" in text


def test_scripted_steps_still_work_with_the_cache(engine, adapt_payload):
    class Scripted:
        name = "scripted"

        def generate_recipe(self, ctx):
            return RecipeDraft(
                title="t",
                ingredients=[{"name": "peito de frango cru", "grams": 400}],
                substitutions=[],
                steps=[DraftStep(text="Cozinhe.", minutes=12)],
                equipment_notes=[],
            )

    engine.llm = Scripted()
    assert engine.adapt(AdaptRequest(**adapt_payload)).steps[0].minutes == 12

"""Integration tests: several real layers working together.

Unlike the unit tests, these use the real TACO CSV (597 foods) and go through
HTTP -> FastAPI -> Pydantic -> RecipeEngine -> TACO -> LLM client -> TTS client.
Only the outside world is replaced: the mock LLM/TTS, a scripted LLM, or a
fake Gemini SDK object. No test needs the network or an API key.
"""
import csv
import io
import wave

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.dependencies import get_engine
from app.main import app
from app.schemas.recipe import RecipeDraft
from app.services.equipment import EquipmentCatalog
from app.services.llm import LLMError, MockLLMClient
from app.services.nutrition import FoodTable
from app.services.recipe_engine import RecipeEngine
from app.services.tts import GeminiTTSClient, MockTTSClient, TTSError


@pytest.fixture(scope="module")
def settings() -> Settings:
    return get_settings()


@pytest.fixture
def real_engine(settings, tmp_path) -> RecipeEngine:
    """Engine with the real TACO table and equipment profiles, but mock LLM and TTS."""
    return RecipeEngine(
        FoodTable.from_csv(settings.taco_path),
        EquipmentCatalog.from_json(settings.equipment_path),
        MockLLMClient(),
        MockTTSClient(),
        tmp_path / "audio",
    )


@pytest.fixture
def real_client(real_engine):
    app.dependency_overrides[get_engine] = lambda: real_engine
    yield TestClient(app)
    app.dependency_overrides.clear()


def _draft(name: str, grams: float) -> RecipeDraft:
    return RecipeDraft(
        title="scripted",
        ingredients=[{"name": name, "grams": grams}],
        substitutions=[],
        steps=[{"text": "Cook it.", "minutes": 5}],
        equipment_notes=[],
    )


class _ScriptedLLM:
    name = "scripted"

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.feedbacks = []

    def generate_recipe(self, ctx):
        self.feedbacks.append(ctx.feedback)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


# ---------- Real TACO data through the whole pipeline ----------


def test_real_taco_table_loads_all_foods(settings):
    with open(settings.taco_path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 597
    assert len(FoodTable.from_csv(settings.taco_path)) == 597


def test_adapt_numbers_match_the_taco_csv(real_client, settings, adapt_payload):
    """Every number in the response must be reproducible from the CSV alone."""
    body = real_client.post("/recipes/adapt", json=adapt_payload).json()
    with open(settings.taco_path, encoding="utf-8-sig", newline="") as f:
        by_id = {int(r["id"]): r for r in csv.DictReader(f)}

    expected_protein = 0.0
    for item in body["nutrition"]["items"]:
        assert item["food_id"] in by_id, f"{item['name']} did not match a TACO food"
        row = by_id[item["food_id"]]
        expected = float(str(row["proteina_g"]).replace(",", ".")) * item["grams"] / 100
        assert item["macros"]["protein_g"] == pytest.approx(expected, abs=0.1)
        expected_protein += expected

    per_serving = body["nutrition"]["per_serving"]["protein_g"]
    assert per_serving == pytest.approx(expected_protein / adapt_payload["servings"], abs=0.2)
    assert body["nutrition"]["source"].startswith("TACO")


def test_full_flow_adapt_get_audio(real_client, real_engine, adapt_payload):
    """adapt -> fetch the stored recipe -> generate audio, all over HTTP."""
    created = real_client.post("/recipes/adapt", json=adapt_payload)
    assert created.status_code == 200
    recipe_id = created.json()["id"]

    fetched = real_client.get(f"/recipes/{recipe_id}")
    assert fetched.status_code == 200 and fetched.json()["title"] == created.json()["title"]

    audio = real_client.post(f"/recipes/{recipe_id}/audio")
    assert audio.status_code == 200
    with wave.open(str(real_engine.audio_dir / f"{recipe_id}.wav")) as wav:
        assert wav.getframerate() == 24000 and wav.getnchannels() == 1
    assert real_client.get(f"/recipes/{recipe_id}").json()["audio_url"] == audio.json()["audio_url"]


def test_unknown_ingredient_is_reported_not_invented(real_client, adapt_payload):
    adapt_payload["ingredients"].append({"name": "xyzzy plasma", "grams": 50})
    body = real_client.post("/recipes/adapt", json=adapt_payload).json()
    assert "xyzzy plasma" in body["nutrition"]["unmatched"]
    assert any("Sem correspondência" in w for w in body["warnings"])


# ---------- Goal correction loop over HTTP ----------


def test_goal_correction_loop_over_http(real_client, real_engine, adapt_payload):
    adapt_payload["goal"] = {"protein_g_per_serving": 40}
    adapt_payload["servings"] = 1
    real_engine.llm = _ScriptedLLM(
        _draft("Pé de moleque", 50),  # first try: far below the goal
        _draft("Peito de frango, sem pele, grelhado", 150),  # corrected try
    )
    body = real_client.post("/recipes/adapt", json=adapt_payload).json()
    assert real_engine.llm.feedbacks[0] is None
    assert "errou a meta" in real_engine.llm.feedbacks[1]
    assert body["goal_check"]["protein_ok"] is True
    assert body["generated_by"] == "scripted"


def test_failed_correction_keeps_the_first_attempt(real_client, real_engine, adapt_payload):
    adapt_payload["goal"] = {"protein_g_per_serving": 40}
    adapt_payload["servings"] = 1
    real_engine.llm = _ScriptedLLM(_draft("Arroz, integral, cozido", 50), LLMError("retry failed"))
    res = real_client.post("/recipes/adapt", json=adapt_payload)
    assert res.status_code == 200
    body = res.json()
    assert len(real_engine.llm.feedbacks) == 2  # the correction was attempted
    assert body["goal_check"]["protein_ok"] is False
    assert any("Meta de proteína não atingida" in w for w in body["warnings"])


def test_airfryer_flow_uses_airfryer_profile(real_client, adapt_payload):
    adapt_payload["equipment"] = "airfryer"
    body = real_client.post("/recipes/adapt", json=adapt_payload).json()
    assert body["equipment_label"] == "Airfryer"
    assert any("190 °C" in step["text"] for step in body["steps"])


# ---------- Error mapping: domain errors become HTTP status codes ----------


def test_empty_model_answer_is_rejected_with_502(real_client, real_engine, adapt_payload):
    empty = RecipeDraft(title="x", ingredients=[], substitutions=[], steps=[], equipment_notes=[])
    real_engine.llm = _ScriptedLLM(empty)
    res = real_client.post("/recipes/adapt", json=adapt_payload)
    assert res.status_code == 502 and "sem ingredientes" in res.json()["detail"]


def test_llm_failure_becomes_502(real_client, real_engine, adapt_payload):
    real_engine.llm = _ScriptedLLM(LLMError("Gemini is down"))
    res = real_client.post("/recipes/adapt", json=adapt_payload)
    assert res.status_code == 502 and "Gemini is down" in res.json()["detail"]


def test_tts_failure_becomes_502(real_client, real_engine, adapt_payload):
    recipe_id = real_client.post("/recipes/adapt", json=adapt_payload).json()["id"]

    class BrokenTTS:
        name = "broken"

        def synthesize(self, text):
            raise TTSError("voice unavailable")

    real_engine.tts = BrokenTTS()
    res = real_client.post(f"/recipes/{recipe_id}/audio")
    assert res.status_code == 502 and "voice unavailable" in res.json()["detail"]


def test_unknown_recipe_returns_404(real_client):
    assert real_client.get("/recipes/does-not-exist").status_code == 404


def test_validation_error_never_reaches_the_llm(real_client, real_engine, adapt_payload):
    real_engine.llm = _ScriptedLLM()  # would crash with IndexError if it were called
    adapt_payload["goal"]["protein_g_per_serving"] = 500
    res = real_client.post("/recipes/adapt", json=adapt_payload)
    assert res.status_code == 422 and real_engine.llm.feedbacks == []


# ---------- Provider selection (.env) ----------


def test_default_providers_are_mock(monkeypatch, tmp_path):
    settings = Settings(_env_file=None, audio_dir=tmp_path / "audio")
    monkeypatch.setattr("app.dependencies.get_settings", lambda: settings)
    engine = get_engine.__wrapped__()
    assert (engine.llm.name, engine.tts.name) == ("mock", "mock")


def test_gemini_provider_requires_an_api_key(monkeypatch, tmp_path):
    settings = Settings(_env_file=None, llm_provider="gemini", audio_dir=tmp_path / "audio")
    monkeypatch.setattr("app.dependencies.get_settings", lambda: settings)
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        get_engine.__wrapped__()


def test_gemini_providers_are_selected_when_configured(monkeypatch, tmp_path):
    settings = Settings(
        _env_file=None, llm_provider="gemini", tts_provider="gemini",
        gemini_api_key="fake-key-for-tests", audio_dir=tmp_path / "audio",
    )
    monkeypatch.setattr("app.dependencies.get_settings", lambda: settings)
    engine = get_engine.__wrapped__()
    assert (engine.llm.name, engine.tts.name) == ("gemini", "gemini")


# ---------- Gemini TTS client with a fake SDK object ----------


def _fake_tts(pcm: bytes | Exception) -> GeminiTTSClient:
    class Models:
        def generate_content(self, **kwargs):
            if isinstance(pcm, Exception):
                raise pcm
            data = type("D", (), {"data": pcm})()
            part = type("P", (), {"inline_data": data})()
            content = type("C", (), {"parts": [part]})()
            return type("R", (), {"candidates": [type("K", (), {"content": content})()]})()

    client = object.__new__(GeminiTTSClient)
    client._client = type("Fake", (), {"models": Models()})()
    client._model, client._voice = "fake-model", "Kore"
    return client


def test_gemini_tts_wraps_raw_pcm_into_a_valid_wav():
    pcm = b"\x00\x01" * 2400  # 0.1 s of 24 kHz mono 16-bit audio
    wav_bytes = _fake_tts(pcm).synthesize("Hello")
    with wave.open(io.BytesIO(wav_bytes)) as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (24000, 1, 2)
        assert wav.getnframes() == 2400


def test_gemini_tts_errors_are_wrapped():
    with pytest.raises(TTSError, match="Gemini TTS"):
        _fake_tts(RuntimeError("boom")).synthesize("Hello")

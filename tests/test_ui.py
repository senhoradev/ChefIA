"""Testes da interface Streamlit: o cliente HTTP e a tela, sem navegador e sem rede.

A tela roda com o AppTest do Streamlit e o cliente fala com a API do FastAPI em memória
(TestClient), então o caminho é o mesmo do uso real: tela, HTTP, motor, TACO e mock.
"""

from pathlib import Path

import httpx
import pytest
from streamlit.testing.v1 import AppTest

import ui.client as ui_client
from app.config import BASE_DIR
from ui.client import ApiClient, ApiError, build_payload, format_error, make_client

UI_FILE = Path(__file__).resolve().parents[1] / "ui" / "streamlit_app.py"


@pytest.fixture
def api(client):
    return ApiClient(http=client)


@pytest.fixture
def app_test(client, monkeypatch):
    monkeypatch.setattr(ui_client, "HTTP_FACTORY", lambda url: client)
    at = AppTest.from_file(str(UI_FILE), default_timeout=30)
    return at.run()


# ---------- payload and errors ----------


def test_build_payload_keeps_only_filled_ingredient_rows():
    payload = build_payload(
        "  Strogonoff  ", "airfryer", 2, 45, None,
        [("peito de frango cru", 400), ("", 50), ("cebola", 0), ("tomate", None), (" arroz ", "100")],
    )
    assert payload["recipe_text"] == "Strogonoff"
    assert payload["goal"] == {"protein_g_per_serving": 45, "calories_kcal_per_serving": None}
    assert payload["ingredients"] == [
        {"name": "peito de frango cru", "grams": 400.0},
        {"name": "arroz", "grams": 100.0},
    ]


def test_format_error_handles_validation_lists_and_plain_text():
    detail = [{"loc": ["body", "goal", "protein_g_per_serving"], "msg": "too big"}, {"loc": [], "msg": "bad"}]
    assert format_error(detail) == "goal > protein_g_per_serving: too big\nbad"
    assert format_error("Receita não encontrada.") == "Receita não encontrada."


# ---------- client against the real API in memory ----------


def test_client_health_adapt_refine_history_and_evaluation(api, adapt_payload):
    assert api.health()["status"] == "ok"
    first = api.adapt(adapt_payload)
    second = api.refine(first["id"], "mais proteína")
    third = api.refine(second["id"], "menos calorias", goal={"protein_g_per_serving": 40})
    assert second["parent_id"] == first["id"] and third["parent_id"] == second["id"]
    assert [t["recipe_id"] for t in api.history(third["id"])["turns"]] == [first["id"], second["id"], third["id"]]
    assert api.evaluation(third["id"])["recipe_id"] == third["id"]


def test_client_downloads_the_audio_file(api, engine, adapt_payload):
    engine.audio_dir = BASE_DIR / "static" / "audio"  # onde a rota de arquivos estáticos serve
    recipe = api.adapt(adapt_payload)
    try:
        assert api.audio(recipe["id"])[:4] == b"RIFF"
    finally:
        (engine.audio_dir / f"{recipe['id']}.wav").unlink(missing_ok=True)


def test_client_turns_api_errors_into_readable_messages(api, adapt_payload):
    with pytest.raises(ApiError, match="Receita não encontrada"):
        api.refine("nao-existe", "mais proteína")
    adapt_payload["goal"]["protein_g_per_serving"] = 500
    with pytest.raises(ApiError, match="goal > protein_g_per_serving"):
        api.adapt(adapt_payload)


def test_client_error_without_json_body_uses_the_raw_text():
    transport = httpx.MockTransport(lambda request: httpx.Response(503, text="Service Unavailable"))
    broken = ApiClient("http://api.test", http=httpx.Client(transport=transport, base_url="http://api.test"))
    with pytest.raises(ApiError, match="Service Unavailable"):
        broken.health()


def test_client_explains_when_the_api_is_offline():
    def refuse(request):
        raise httpx.ConnectError("refused")

    offline = ApiClient("http://localhost:9", http=httpx.Client(transport=httpx.MockTransport(refuse), base_url="http://localhost:9"))
    with pytest.raises(ApiError, match="Ela está rodando"):
        offline.health()


def test_make_client_uses_the_test_factory_only_when_it_is_set(monkeypatch):
    sentinel = httpx.Client(base_url="http://factory.test")
    monkeypatch.setattr(ui_client, "HTTP_FACTORY", lambda url: sentinel)
    assert make_client("http://x").base_url == "http://x" and make_client("http://x")._http is sentinel
    monkeypatch.setattr(ui_client, "HTTP_FACTORY", None)
    assert make_client("http://real.test/")._http is not sentinel


# ---------- the Streamlit screen ----------


def test_screen_starts_with_the_api_status_and_a_hint(app_test):
    assert not app_test.exception
    assert "API online" in app_test.sidebar.success[0].value
    assert "Descreva a receita" in app_test.info[0].value
    assert len(app_test.chat_input) == 1


def test_screen_shows_an_error_when_the_api_is_offline(monkeypatch):
    def refuse(request):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(
        ui_client, "HTTP_FACTORY",
        lambda url: httpx.Client(transport=httpx.MockTransport(refuse), base_url=url),
    )
    at = AppTest.from_file(str(UI_FILE), default_timeout=30).run()
    assert not at.exception and "Ela está rodando" in at.sidebar.error[0].value


def test_first_message_adapts_the_recipe_and_shows_the_numbers(app_test):
    app_test.chat_input[0].set_value("Strogonoff de frango cremoso").run()
    assert not app_test.exception
    assert app_test.subheader[0].value == "Strogonoff de frango cremoso hiperproteico"
    assert {m.label for m in app_test.metric} >= {"Proteína", "Calorias", "Gordura", "Carboidratos"}
    assert any(m.label == "Nota geral" for m in app_test.metric)
    assert any("Tempo de resposta" in c.value for c in app_test.caption)


def test_next_messages_refine_the_same_recipe_and_fill_the_history(app_test):
    app_test.chat_input[0].set_value("Strogonoff de frango cremoso").run()
    app_test.chat_input[0].set_value("mais proteína").run()
    assert not app_test.exception
    titles = [s.value for s in app_test.subheader if "hiperproteico" in s.value]
    assert len(titles) == 2
    history = " ".join(m.value for m in app_test.sidebar.markdown)
    assert "1. Receita inicial" in history and "2. mais proteína" in history
    assert app_test.session_state.current["parent_id"] is not None


def test_new_conversation_clears_the_chat(app_test):
    app_test.chat_input[0].set_value("Strogonoff de frango cremoso").run()
    next(b for b in app_test.sidebar.button if b.label == "Nova conversa").click().run()
    assert app_test.session_state.current is None and not app_test.session_state.messages
    assert not [s for s in app_test.subheader if "hiperproteico" in s.value]


def _widget(elements, label):
    return next(e for e in elements if e.label.startswith(label))


def test_audio_button_downloads_the_wav_and_shows_the_player(app_test, engine):
    engine.audio_dir = BASE_DIR / "static" / "audio"
    app_test.chat_input[0].set_value("Strogonoff de frango cremoso").run()
    recipe_id = app_test.session_state.current["id"]
    try:
        app_test.button(key=f"audio-{recipe_id}").click().run()
        assert not app_test.exception
        assert app_test.session_state.audio[recipe_id][:4] == b"RIFF"
        assert len(app_test.get("audio")) == 1
    finally:
        (engine.audio_dir / f"{recipe_id}.wav").unlink(missing_ok=True)


def test_audio_failure_is_shown_without_breaking_the_screen(app_test, engine):
    from app.services.tts import TTSError

    class BrokenVoice:
        name = "broken"

        def synthesize(self, text):
            raise TTSError("voz fora do ar")

    engine.tts = BrokenVoice()
    app_test.chat_input[0].set_value("Strogonoff de frango cremoso").run()
    app_test.button(key=f"audio-{app_test.session_state.current['id']}").click().run()
    assert not app_test.exception and any("voz fora do ar" in e.value for e in app_test.error)


def test_evaluation_and_history_errors_do_not_break_the_screen(app_test, monkeypatch):
    def refuse(self, recipe_id):
        raise ApiError("avaliação indisponível")

    monkeypatch.setattr(ui_client.ApiClient, "evaluation", refuse)
    monkeypatch.setattr(ui_client.ApiClient, "history", refuse)
    app_test.chat_input[0].set_value("Strogonoff de frango cremoso").run()
    assert not app_test.exception
    assert len([e for e in app_test.main.error if "avaliação indisponível" in e.value]) == 1
    assert any("avaliação indisponível" in e.value for e in app_test.sidebar.error)


def test_sidebar_goal_can_be_reused_when_refining(app_test):
    app_test.chat_input[0].set_value("Strogonoff de frango cremoso").run()
    _widget(app_test.sidebar.number_input, "Proteína").set_value(60).run()
    _widget(app_test.sidebar.checkbox, "Usar a meta acima").set_value(True).run()
    app_test.chat_input[0].set_value("mais proteína").run()
    recipe = app_test.session_state.current
    assert recipe["goal_check"]["protein_delta_g"] == round(recipe["nutrition"]["per_serving"]["protein_g"] - 60, 1)


def test_calorie_goal_is_optional(app_test):
    _widget(app_test.sidebar.checkbox, "Definir meta de calorias").set_value(False).run()
    app_test.chat_input[0].set_value("Strogonoff de frango cremoso").run()
    assert not app_test.exception
    assert app_test.session_state.current["goal_check"]["calories_ok"] is None


def test_api_error_appears_in_the_chat(app_test, engine):
    from app.services.llm import LLMError

    class Broken:
        name = "broken"

        def generate_recipe(self, ctx):
            raise LLMError("modelo fora do ar")

    engine.llm = Broken()
    app_test.chat_input[0].set_value("Strogonoff de frango cremoso").run()
    assert not app_test.exception
    assert any("modelo fora do ar" in e.value for e in app_test.error)
    assert app_test.session_state.current is None

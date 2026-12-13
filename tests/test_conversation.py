import pytest

from app.schemas.recipe import AdaptRequest, DraftStep, RecipeDraft
from app.services.llm import LLMError, MockLLMClient, RecipeContext, build_prompt, conversation_text
from app.services.recipe_engine import MAX_CONTEXT_TURNS


class _Recorder(MockLLMClient):
    """Mock que guarda o contexto de cada chamada."""

    def __init__(self):
        self.seen: list[RecipeContext] = []

    def generate_recipe(self, ctx):
        self.seen.append(ctx)
        return super().generate_recipe(ctx)


class _Scripted:
    name = "scripted"

    def __init__(self, *drafts):
        self.drafts = list(drafts)
        self.feedbacks = []

    def generate_recipe(self, ctx):
        self.feedbacks.append(ctx.feedback)
        return self.drafts.pop(0) if len(self.drafts) > 1 else self.drafts[0]


def _draft(minutes, grams=400):
    return RecipeDraft(
        title="Frango",
        ingredients=[{"name": "peito de frango cru", "grams": grams}],
        substitutions=[],
        steps=[DraftStep(text="Asse.", minutes=minutes)],
        equipment_notes=[],
    )


AIRFRYER_REQUEST = {
    "recipe_text": "Frango na airfryer",
    "equipment": "airfryer",
    "servings": 2,
    "goal": {"protein_g_per_serving": 40},
    "ingredients": [{"name": "peito de frango cru", "grams": 400}],
}


def _adapt(client, payload):
    res = client.post("/recipes/adapt", json=payload)
    assert res.status_code == 200, res.text
    return res.json()


def _refine(client, recipe_id, instruction, **extra):
    return client.post(f"/recipes/{recipe_id}/refine", json={"instruction": instruction, **extra})


# ---------- refinement over HTTP ----------


def test_refine_links_the_new_recipe_to_its_parent(client, adapt_payload):
    first = _adapt(client, adapt_payload)
    res = _refine(client, first["id"], "mais proteína")
    assert res.status_code == 200
    second = res.json()
    assert second["id"] != first["id"]
    assert second["parent_id"] == first["id"] and second["instruction"] == "mais proteína"
    assert first["parent_id"] is None and first["instruction"] is None


def test_more_protein_raises_the_main_protein_and_the_numbers_follow(client, adapt_payload):
    first = _adapt(client, adapt_payload)
    second = _refine(client, first["id"], "quero mais proteína").json()
    assert first["ingredients"][0]["grams"] == 400 and second["ingredients"][0]["grams"] == 500
    assert first["nutrition"]["per_serving"]["protein_g"] == 43
    assert second["nutrition"]["per_serving"]["protein_g"] == 53
    assert any("Pedido aplicado" in note for note in second["equipment_notes"])


def test_fewer_calories_cuts_the_most_caloric_ingredient(client, adapt_payload):
    first = _adapt(client, adapt_payload)
    second = _refine(client, first["id"], "menos calorias, por favor").json()
    assert second["ingredients"][0]["grams"] == 320
    assert second["nutrition"]["per_serving"]["calories_kcal"] < first["nutrition"]["per_serving"]["calories_kcal"]


def test_a_free_text_request_is_recorded_without_changing_the_amounts(client, adapt_payload):
    first = _adapt(client, adapt_payload)
    second = _refine(client, first["id"], "sirva com salada").json()
    assert second["ingredients"] == first["ingredients"]
    assert "Pedido registrado: sirva com salada" in second["equipment_notes"]


def test_refine_accepts_a_new_goal(client, adapt_payload):
    first = _adapt(client, adapt_payload)
    goal = {"protein_g_per_serving": 60, "calories_kcal_per_serving": 400}
    second = _refine(client, first["id"], "suba a meta", goal=goal).json()
    assert second["goal_check"]["protein_delta_g"] == round(
        second["nutrition"]["per_serving"]["protein_g"] - 60, 1
    )
    assert first["goal_check"]["protein_ok"] and not second["goal_check"]["protein_ok"]


def test_refine_validates_the_instruction(client, adapt_payload):
    first = _adapt(client, adapt_payload)
    assert _refine(client, first["id"], "ok").status_code == 422
    assert _refine(client, first["id"], "x" * 501).status_code == 422


def test_refine_unknown_recipe_returns_404(client):
    assert _refine(client, "nao-existe", "mais proteína").status_code == 404


def test_refine_llm_failure_becomes_502(client, engine, adapt_payload):
    first = _adapt(client, adapt_payload)

    class Broken:
        name = "broken"

        def generate_recipe(self, ctx):
            raise LLMError("fora do ar")

    engine.llm = Broken()
    res = _refine(client, first["id"], "mais proteína")
    assert res.status_code == 502 and res.json()["detail"] == "fora do ar"


# ---------- history ----------


def test_history_lists_the_conversation_from_the_first_recipe(client, adapt_payload):
    first = _adapt(client, adapt_payload)
    second = _refine(client, first["id"], "mais proteína").json()
    third = _refine(client, second["id"], "menos calorias").json()

    turns = client.get(f"/recipes/{third['id']}/history").json()["turns"]
    assert [t["recipe_id"] for t in turns] == [first["id"], second["id"], third["id"]]
    assert [t["instruction"] for t in turns] == [None, "mais proteína", "menos calorias"]
    assert turns[0]["parent_id"] is None and turns[2]["parent_id"] == second["id"]
    assert turns[1]["protein_g_per_serving"] == 53


def test_history_of_a_first_recipe_has_a_single_turn(client, adapt_payload):
    first = _adapt(client, adapt_payload)
    assert len(client.get(f"/recipes/{first['id']}/history").json()["turns"]) == 1


def test_history_of_an_unknown_recipe_returns_404(client):
    assert client.get("/recipes/nao-existe/history").status_code == 404


# ---------- context management ----------


def test_only_the_latest_requests_reach_the_model(engine, adapt_payload):
    engine.llm = _Recorder()
    recipe = engine.adapt(AdaptRequest(**adapt_payload))
    for n in range(1, 7):
        recipe = engine.refine(recipe.id, f"pedido {n}")

    last = engine.llm.seen[-1]
    assert len(last.instructions) == MAX_CONTEXT_TURNS
    assert last.instructions[-1] == "pedido 6" and last.instructions[0] == "pedido 3"
    assert engine.llm.seen[0].instructions == [] and engine.llm.seen[0].previous_recipe is None
    assert last.previous_recipe and recipe.title in last.previous_recipe


def test_prompt_carries_the_conversation_only_for_a_refinement(engine, adapt_payload):
    engine.llm = _Recorder()
    first = engine.adapt(AdaptRequest(**adapt_payload))
    engine.refine(first.id, "sem cebola")

    first_prompt = build_prompt(engine.llm.seen[0])
    refine_prompt = build_prompt(engine.llm.seen[1])
    assert "NOVO PEDIDO" not in first_prompt
    assert "NOVO PEDIDO: sem cebola" in refine_prompt and "Receita atual" in refine_prompt
    assert "Pedidos anteriores" not in refine_prompt


def test_earlier_requests_are_listed_in_the_prompt(engine, adapt_payload):
    engine.llm = _Recorder()
    first = engine.adapt(AdaptRequest(**adapt_payload))
    second = engine.refine(first.id, "sem cebola")
    engine.refine(second.id, "mais proteína")
    prompt = build_prompt(engine.llm.seen[-1])
    assert "Pedidos anteriores, do mais antigo ao mais recente: sem cebola" in prompt
    assert "NOVO PEDIDO: mais proteína" in prompt


def test_conversation_text_is_empty_without_context(engine, adapt_payload):
    engine.llm = _Recorder()
    engine.adapt(AdaptRequest(**adapt_payload))
    assert conversation_text(engine.llm.seen[0]) == ""


# ---------- domain scope ----------


def test_request_with_no_known_food_is_out_of_scope(client, engine):
    engine.llm = _Recorder()
    payload = {
        "recipe_text": "Como instalar um sistema operacional",
        "equipment": "airfryer",
        "servings": 1,
        "goal": {"protein_g_per_serving": 30},
        "ingredients": [{"name": "notebook", "grams": 100}, {"name": "teclado", "grams": 50}],
    }
    res = client.post("/recipes/adapt", json=payload)
    assert res.status_code == 422
    assert "TACO" in res.json()["detail"]
    assert engine.llm.seen == []  # o modelo nem foi chamado


def test_one_unknown_ingredient_among_foods_blocks_the_request(client, engine, adapt_payload):
    engine.llm = recorder = _Recorder()
    adapt_payload["ingredients"].append({"name": "notebook", "grams": 100})
    res = client.post("/recipes/adapt", json=adapt_payload)
    assert res.status_code == 422 and res.json()["unmatched"] == ["notebook"]
    assert recorder.seen == []


# ---------- equipment alignment ----------


def test_out_of_range_time_triggers_one_correction_with_feedback(client, engine):
    engine.llm = _Scripted(_draft(60), _draft(20))
    recipe = _adapt(client, AIRFRYER_REQUEST)
    assert engine.llm.feedbacks[0] is None
    assert "faixas do equipamento" in engine.llm.feedbacks[1]
    assert recipe["steps"][0]["minutes"] == 20
    assert not any("equipamento" in w for w in recipe["warnings"])


def test_remaining_equipment_issue_is_returned_as_a_warning(client, engine):
    engine.llm = _Scripted(_draft(60))
    recipe = _adapt(client, AIRFRYER_REQUEST)
    assert len(engine.llm.feedbacks) == 2
    assert any("Fora das faixas do equipamento" in w and "60 min" in w for w in recipe["warnings"])


def test_no_correction_is_asked_when_goal_and_equipment_are_fine(client, engine):
    engine.llm = _Scripted(_draft(20), _draft(60))
    recipe = _adapt(client, AIRFRYER_REQUEST)
    assert recipe["steps"][0]["minutes"] == 20 and len(engine.llm.feedbacks) == 1


def test_a_correction_that_is_not_better_is_discarded(client, engine):
    engine.llm = _Scripted(_draft(60), _draft(70))
    recipe = _adapt(client, AIRFRYER_REQUEST)
    assert len(engine.llm.feedbacks) == 2 and recipe["steps"][0]["minutes"] == 60


# ---------- evaluation endpoint ----------


def test_evaluation_endpoint_returns_the_metrics(client, adapt_payload):
    recipe = _adapt(client, adapt_payload)
    report = client.get(f"/recipes/{recipe['id']}/evaluation").json()
    assert report["recipe_id"] == recipe["id"] and report["passed"] is True
    assert {m["name"] for m in report["metrics"]} >= {"protein_goal", "taco_coverage", "equipment_times"}


def test_evaluation_of_an_unknown_recipe_returns_404(client):
    assert client.get("/recipes/nao-existe/evaluation").status_code == 404


@pytest.mark.parametrize("path", ["/recipes/x/refine", "/recipes/x/history", "/recipes/x/evaluation"])
def test_new_routes_are_in_the_openapi_document(client, path):
    assert path.replace("/x/", "/{recipe_id}/") in client.get("/openapi.json").json()["paths"]

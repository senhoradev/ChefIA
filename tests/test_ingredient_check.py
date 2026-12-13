import pytest

from app.schemas.recipe import RecipeDraft


class _Scripted:
    name = "scripted"

    def __init__(self, *drafts):
        self.drafts = list(drafts)
        self.feedbacks = []

    def generate_recipe(self, ctx):
        self.feedbacks.append(ctx.feedback)
        return self.drafts.pop(0) if len(self.drafts) > 1 else self.drafts[0]


def _draft(*foods, minutes=12):
    return RecipeDraft(
        title="Frango",
        ingredients=[{"name": n, "grams": g} for n, g in foods],
        substitutions=[],
        steps=[{"text": "Cozinhe.", "minutes": minutes}] * 3,
        equipment_notes=[],
    )


def _payload():
    return {
        "recipe_text": "Frango simples",
        "equipment": "pressure_cooker",
        "servings": 2,
        "goal": {"protein_g_per_serving": 40},
        "ingredients": [{"name": "peito de frango cru", "grams": 400}],
    }


def _check(client, *items):
    res = client.post("/foods/check", json={"ingredients": [{"name": n, "grams": g} for n, g in items]})
    assert res.status_code == 200, res.text
    return res.json()


# ---------- POST /foods/check ----------


def test_found_ingredient_shows_the_taco_food(real_client):
    body = _check(real_client, ("cebola", 80))
    item = body["items"][0]
    assert body["all_found"] is True and item["found"] is True
    assert item["food"]["name"] == "Cebola, crua" and item["suggestions"] == []


def test_unknown_ingredient_gets_up_to_two_suggestions_from_taco(real_client):
    body = _check(real_client, ("frango recheado", 100))
    item = body["items"][0]
    assert body["all_found"] is False and item["found"] is False and item["food"] is None
    assert 1 <= len(item["suggestions"]) <= 2
    assert all(s["score"] >= 0.45 and s["name"] for s in item["suggestions"])


def test_something_that_is_not_food_gets_no_suggestion_only_the_option_to_discard(real_client):
    item = _check(real_client, ("notebook", 100))["items"][0]
    assert item["found"] is False and item["suggestions"] == []


def test_check_reports_each_ingredient_in_order(real_client):
    body = _check(real_client, ("cebola", 80), ("notebook", 100), ("peito de frango cru", 400))
    assert [i["found"] for i in body["items"]] == [True, False, True] and body["all_found"] is False


@pytest.mark.parametrize(
    "ingredients",
    [[], [{"name": "a", "grams": 100}], [{"name": "cebola", "grams": 0}], [{"name": "cebola", "grams": 9000}]],
)
def test_check_validates_its_input(real_client, ingredients):
    assert real_client.post("/foods/check", json={"ingredients": ingredients}).status_code == 422


# ---------- adapt refuses unknown ingredients ----------


def test_adapt_refuses_a_mix_and_lists_every_unknown_ingredient(real_client, real_engine):
    payload = _payload()
    payload["ingredients"] += [{"name": "notebook", "grams": 100}, {"name": "teclado", "grams": 50}]
    real_engine.llm = llm = _Scripted(_draft(("peito de frango cru", 400)))
    res = real_client.post("/recipes/adapt", json=payload)
    assert res.status_code == 422
    body = res.json()
    assert body["unmatched"] == ["notebook", "teclado"] and "TACO" in body["detail"]
    assert "notebook, teclado" in body["detail"] and llm.feedbacks == []  # o modelo nem foi chamado


def test_resending_with_the_chosen_suggestion_works(real_client):
    payload = _payload()
    payload["ingredients"].append({"name": "frango recheado", "grams": 100})
    assert real_client.post("/recipes/adapt", json=payload).status_code == 422
    suggestion = _check(real_client, ("frango recheado", 100))["items"][0]["suggestions"][0]["name"]
    payload["ingredients"][-1]["name"] = suggestion
    assert real_client.post("/recipes/adapt", json=payload).status_code == 200


# ---------- foods the model adds on its own ----------


def test_a_food_added_by_the_model_that_is_not_in_taco_is_removed_with_a_warning(real_client, real_engine):
    real_engine.llm = _Scripted(_draft(("peito de frango cru", 400), ("xyzzy plasma", 30)))
    recipe = real_client.post("/recipes/adapt", json=_payload()).json()
    assert [i["name"] for i in recipe["ingredients"]] == ["peito de frango cru"]
    assert recipe["nutrition"]["unmatched"] == []
    assert all(i["macros"] for i in recipe["nutrition"]["items"])
    assert any("Removido da receita: xyzzy plasma" in w for w in recipe["warnings"])


def test_the_model_is_asked_once_to_stay_inside_taco(real_client, real_engine):
    real_engine.llm = llm = _Scripted(
        _draft(("peito de frango cru", 400), ("xyzzy plasma", 30)),
        _draft(("peito de frango cru", 400)),
    )
    recipe = real_client.post("/recipes/adapt", json=_payload()).json()
    assert "xyzzy plasma" in llm.feedbacks[1] and "TACO" in llm.feedbacks[1]
    assert not any("Removido" in w for w in recipe["warnings"])  # a correção resolveu


def test_a_recipe_made_only_of_unknown_foods_is_an_error(real_client, real_engine):
    real_engine.llm = _Scripted(_draft(("xyzzy plasma", 30)))
    res = real_client.post("/recipes/adapt", json=_payload())
    assert res.status_code == 502 and "TACO" in res.json()["detail"]

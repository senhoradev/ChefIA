"""User acceptance scenarios (UA-01 to UA-10), written as what a user does and expects.

Each test uses the real TACO table and goes through HTTP, like a person using the API or the
interface. The scenarios are described in docs/acceptance-tests.md. The mock replaces the AI
and the voice, so the checks cover what the product guarantees by code.
"""

import wave

import pytest


def _stroganoff():
    return {
        "recipe_text": "Strogonoff de frango cremoso",
        "equipment": "pressure_cooker",
        "servings": 2,
        "goal": {"protein_g_per_serving": 45, "calories_kcal_per_serving": 300},
        "ingredients": [
            {"name": "peito de frango cru", "grams": 400},
            {"name": "cebola", "grams": 80},
            {"name": "tomate", "grams": 100},
            {"name": "creme de leite", "grams": 100},
        ],
    }


def _chicken_airfryer():
    return {
        "recipe_text": "Frango com iogurte",
        "equipment": "airfryer",
        "servings": 2,
        "goal": {"protein_g_per_serving": 40},
        "ingredients": [
            {"name": "peito de frango cru", "grams": 400},
            {"name": "cebola", "grams": 100},
            {"name": "iogurte natural desnatado", "grams": 150},
        ],
    }


def test_ua01_stroganoff_with_45_g_of_protein_in_the_pressure_cooker(real_client):
    res = real_client.post("/recipes/adapt", json=_stroganoff())
    assert res.status_code == 200
    recipe = res.json()
    assert recipe["equipment_label"] == "Panela de pressão elétrica"
    assert recipe["goal_check"]["protein_ok"] is True
    assert recipe["nutrition"]["source"].startswith("TACO")
    assert recipe["substitutions"] and len(recipe["steps"]) >= 3
    assert "nutricionista" in recipe["disclaimer"]


def test_ua02_chicken_onion_and_yogurt_in_the_air_fryer_with_40_g(real_client):
    recipe = real_client.post("/recipes/adapt", json=_chicken_airfryer()).json()
    assert recipe["equipment_label"] == "Airfryer"
    assert recipe["goal_check"]["protein_ok"] is True
    assert recipe["nutrition"]["unmatched"] == []
    assert any("°C" in step["text"] for step in recipe["steps"])


def test_ua03_listening_to_the_steps_while_cooking(real_client, real_engine):
    recipe_id = real_client.post("/recipes/adapt", json=_stroganoff()).json()["id"]
    audio = real_client.post(f"/recipes/{recipe_id}/audio")
    assert audio.status_code == 200 and audio.json()["format"] == "wav"
    with wave.open(str(real_engine.audio_dir / f"{recipe_id}.wav")) as wav:
        assert wav.getnchannels() == 1 and wav.getframerate() == 24000 and wav.getnframes() > 0
    assert real_client.get(f"/recipes/{recipe_id}").json()["audio_url"] == audio.json()["audio_url"]


def test_ua04_an_impossible_goal_is_refused_with_a_clear_message(real_client):
    payload = _stroganoff()
    payload["goal"]["protein_g_per_serving"] = 500
    res = real_client.post("/recipes/adapt", json=payload)
    assert res.status_code == 422
    assert "protein_g_per_serving" in str(res.json()["detail"])


def test_ua05_a_request_that_is_not_about_food_is_refused(real_client):
    payload = _stroganoff()
    payload["recipe_text"] = "Como configurar um roteador"
    payload["ingredients"] = [{"name": "roteador", "grams": 100}, {"name": "cabo de rede", "grams": 50}]
    res = real_client.post("/recipes/adapt", json=payload)
    assert res.status_code == 422 and "TACO" in res.json()["detail"]


def test_ua06_an_unknown_ingredient_is_refused_with_suggestions_or_can_be_discarded(real_client):
    payload = _stroganoff()
    payload["ingredients"].append({"name": "frango recheado", "grams": 50})

    refused = real_client.post("/recipes/adapt", json=payload)
    assert refused.status_code == 422 and refused.json()["unmatched"] == ["frango recheado"]

    check = real_client.post("/foods/check", json={"ingredients": payload["ingredients"]}).json()
    unknown = next(i for i in check["items"] if not i["found"])
    assert unknown["name"] == "frango recheado" and 1 <= len(unknown["suggestions"]) <= 2

    payload["ingredients"].remove({"name": "frango recheado", "grams": 50})  # discarded
    assert real_client.post("/recipes/adapt", json=payload).status_code == 200


def test_ua07_asking_for_more_protein_continues_the_conversation(real_client):
    first = real_client.post("/recipes/adapt", json=_stroganoff()).json()
    second = real_client.post(
        f"/recipes/{first['id']}/refine", json={"instruction": "mais proteína"}
    ).json()
    assert second["nutrition"]["per_serving"]["protein_g"] > first["nutrition"]["per_serving"]["protein_g"]
    turns = real_client.get(f"/recipes/{second['id']}/history").json()["turns"]
    assert [t["instruction"] for t in turns] == [None, "mais proteína"]


def test_ua08_the_quality_of_a_recipe_can_be_checked(real_client):
    recipe_id = real_client.post("/recipes/adapt", json=_chicken_airfryer()).json()["id"]
    report = real_client.get(f"/recipes/{recipe_id}/evaluation").json()
    assert report["passed"] is True and report["overall_score"] > 0.9
    assert {m["name"] for m in report["metrics"]} >= {"protein_goal", "taco_coverage", "equipment_times"}


def test_ua09_a_missing_recipe_says_so(real_client):
    res = real_client.get("/recipes/does-not-exist")
    assert res.status_code == 404 and res.json()["detail"] == "Receita não encontrada."


@pytest.mark.parametrize("payload_factory", [_stroganoff, _chicken_airfryer])
def test_ua10_cooking_times_stay_inside_the_manual_ranges(real_client, payload_factory):
    recipe = real_client.post("/recipes/adapt", json=payload_factory()).json()
    assert not any("equipamento" in w for w in recipe["warnings"])
    metrics = real_client.get(f"/recipes/{recipe['id']}/evaluation").json()["metrics"]
    assert next(m for m in metrics if m["name"] == "equipment_times")["passed"] is True

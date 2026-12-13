from app.schemas.recipe import AdaptRequest, DraftStep, Equipment, IngredientNutrition, Macros, RecipeDraft
from app.services.evaluation import equipment_issues, evaluate_recipe
from app.services.recipe_engine import build_warnings, evaluate_goal


class _Scripted:
    name = "scripted"

    def __init__(self, *drafts):
        self.drafts = list(drafts)

    def generate_recipe(self, ctx):
        # a última resposta se repete se o motor pedir uma correção
        return self.drafts.pop(0) if len(self.drafts) > 1 else self.drafts[0]


def _draft(steps, grams=400):
    return RecipeDraft(
        title="Frango",
        ingredients=[{"name": "peito de frango cru", "grams": grams}],
        substitutions=[],
        steps=steps,
        equipment_notes=[],
    )


def _request(equipment="pressure_cooker"):
    return AdaptRequest(
        recipe_text="Frango simples",
        equipment=equipment,
        servings=2,
        goal={"protein_g_per_serving": 40},
        ingredients=[{"name": "peito de frango cru", "grams": 400}],
    )


def _metric(report, name):
    return next(m for m in report.metrics if m.name == name)


def test_equipment_bounds_come_from_the_manuals(equipment):
    assert equipment.time_bounds(Equipment.airfryer) == (10, 28)
    assert equipment.time_bounds(Equipment.pressure_cooker) == (8, 90)
    assert equipment.temperature_bounds(Equipment.airfryer) == (180, 190)
    assert equipment.temperature_bounds(Equipment.pressure_cooker) is None


def test_steps_inside_the_ranges_have_no_issues(equipment):
    steps = [DraftStep(text="Asse a 190 °C.", minutes=20), DraftStep(text="Sirva.", minutes=None)]
    assert equipment_issues(steps, Equipment.airfryer, equipment) == []


def test_main_step_outside_the_time_range_is_reported(equipment):
    issues = equipment_issues([DraftStep(text="Asse.", minutes=60)], Equipment.airfryer, equipment)
    assert len(issues) == 1 and "60 min" in issues[0] and "10-28" in issues[0]


def test_short_preparation_steps_do_not_count_as_the_cooking_time(equipment):
    steps = [DraftStep(text="Pré-aqueça.", minutes=3), DraftStep(text="Asse.", minutes=15)]
    assert equipment_issues(steps, Equipment.airfryer, equipment) == []


def test_temperature_outside_the_range_is_reported_once(equipment):
    steps = [
        DraftStep(text="Asse a 230 °C.", minutes=15),
        DraftStep(text="Vire e continue a 230 °C.", minutes=None),
    ]
    issues = equipment_issues(steps, Equipment.airfryer, equipment)
    assert issues == ["230 °C está fora da faixa de 180-190 °C do equipamento"]


def test_safety_temperature_is_not_treated_as_oven_temperature(equipment):
    steps = [DraftStep(text="Confira se o centro passou de 74 °C.", minutes=15)]
    assert equipment_issues(steps, Equipment.airfryer, equipment) == []


def test_pressure_cooker_has_no_temperature_check(equipment):
    steps = [DraftStep(text="Cozinhe a 300 °C.", minutes=15)]
    assert equipment_issues(steps, Equipment.pressure_cooker, equipment) == []


def test_good_recipe_passes_every_metric(engine, adapt_payload):
    recipe = engine.adapt(AdaptRequest(**adapt_payload))
    report = evaluate_recipe(recipe, engine.equipment)
    assert report.recipe_id == recipe.id
    assert [m.name for m in report.metrics] == [
        "protein_goal",
        "calorie_goal",
        "taco_coverage",
        "equipment_times",
        "structure",
    ]
    assert report.passed and all(m.passed for m in report.metrics)
    assert 0.98 < report.overall_score <= 1


def test_calorie_metric_is_left_out_when_there_is_no_calorie_goal(engine):
    recipe = engine.adapt(_request())
    names = [m.name for m in evaluate_recipe(recipe, engine.equipment).metrics]
    assert "calorie_goal" not in names


def test_missed_protein_goal_fails_the_metric_with_a_proportional_score(engine):
    engine.llm = _Scripted(_draft([DraftStep(text="Cozinhe.", minutes=12)] * 3, grams=200))
    recipe = engine.adapt(_request())
    protein = _metric(evaluate_recipe(recipe, engine.equipment), "protein_goal")
    assert not protein.passed and protein.score == 0.5


def test_unmatched_ingredients_lower_the_taco_coverage(engine):
    recipe = engine.adapt(_request())
    extra = IngredientNutrition(name="molho secreto", grams=50)
    nutrition = recipe.nutrition.model_copy(update={"items": [*recipe.nutrition.items, extra]})
    coverage = _metric(evaluate_recipe(recipe.model_copy(update={"nutrition": nutrition}), engine.equipment), "taco_coverage")
    assert coverage.score == 0.5 and not coverage.passed


def test_recipe_without_times_fails_the_equipment_metric(engine):
    engine.llm = _Scripted(_draft([DraftStep(text="Cozinhe.")] * 3))
    recipe = engine.adapt(_request())
    metric = _metric(evaluate_recipe(recipe, engine.equipment), "equipment_times")
    assert not metric.passed and metric.score == 0 and "nenhum passo" in metric.detail


def test_out_of_range_time_fails_the_equipment_metric(engine):
    engine.llm = _Scripted(_draft([DraftStep(text="Asse.", minutes=60)] * 3))
    recipe = engine.adapt(_request("airfryer"))
    metric = _metric(evaluate_recipe(recipe, engine.equipment), "equipment_times")
    assert not metric.passed and metric.score == 0.5


def test_short_or_long_steps_fail_the_structure_metric(engine):
    engine.llm = _Scripted(_draft([DraftStep(text="x" * 300, minutes=12)]))
    recipe = engine.adapt(_request())
    metric = _metric(evaluate_recipe(recipe, engine.equipment), "structure")
    assert not metric.passed
    assert "pelo menos 3 passos" in metric.detail and "240 caracteres" in metric.detail


def test_equipment_issues_become_warnings():
    macros = Macros(calories_kcal=300, protein_g=40, fat_g=5, carbs_g=10, fiber_g=1)
    check = evaluate_goal(macros, _request().goal)
    warnings = build_warnings([], check, issues=["o passo principal leva 60 min"])
    assert warnings == ["Fora das faixas do equipamento: o passo principal leva 60 min."]


def test_scores_stay_between_zero_and_one(engine):
    engine.llm = _Scripted(_draft([DraftStep(text="x" * 300)], grams=10))
    recipe = engine.adapt(_request())
    report = evaluate_recipe(recipe, engine.equipment)
    assert all(0 <= m.score <= 1 for m in report.metrics)
    assert 0 <= report.overall_score <= 1 and not report.passed


def test_unmatched_names_still_produce_a_warning_if_they_reach_the_response():
    macros = Macros(calories_kcal=300, protein_g=40, fat_g=5, carbs_g=10, fiber_g=1)
    check = evaluate_goal(macros, _request().goal)
    warnings = build_warnings(["molho secreto"], check)
    assert warnings and "Sem correspondência na TACO: molho secreto" in warnings[0]

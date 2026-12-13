import pytest

from app.config import BASE_DIR
from app.schemas.recipe import AdaptRequest
from app.services.eval_suite import format_report, load_cases, run_suite
from app.services.llm import LLMError

CASES_FILE = BASE_DIR / "data" / "eval_cases.json"


class _Broken:
    name = "broken"

    def generate_recipe(self, ctx):
        raise LLMError("fora do ar")


def test_cases_file_is_valid_and_has_unique_ids():
    cases = load_cases(CASES_FILE)
    assert len(cases) >= 6
    assert len({c["id"] for c in cases}) == len(cases)
    for case in cases:
        AdaptRequest.model_validate(case["request"])


def test_cases_cover_both_equipments_and_an_unknown_ingredient():
    cases = load_cases(CASES_FILE)
    assert {c["request"]["equipment"] for c in cases} == {"airfryer", "pressure_cooker"}
    assert any(c["id"].startswith("unknown") for c in cases)


def test_suite_runs_every_case_on_the_real_taco_table(real_engine):
    cases = load_cases(CASES_FILE)
    summary = run_suite(real_engine, cases)
    assert summary["provider"] == "mock"
    assert summary["cases"] == summary["evaluated"] == len(cases) and summary["errors"] == 0
    assert 0 <= summary["pass_rate"] <= 1 and 0 < summary["mean_score"] <= 1
    assert set(summary["metric_pass_rate"]) == {
        "protein_goal", "calorie_goal", "taco_coverage", "equipment_times", "structure"
    }
    assert summary["mean_protein_error_pct"] >= 0


def _quality(summary):
    """Só o que mede qualidade: o tempo e as chamadas mudam com o cache e com a máquina."""
    timing = {"seconds", "llm_calls"}
    return [{k: v for k, v in row.items() if k not in timing} for row in summary["rows"]]


def test_the_suite_is_deterministic_with_the_mock(real_engine):
    cases = load_cases(CASES_FILE)
    first, second = run_suite(real_engine, cases), run_suite(real_engine, cases)
    assert _quality(first) == _quality(second) and first["pass_rate"] == second["pass_rate"]


def test_the_suite_reports_time_and_model_calls(real_engine):
    summary = run_suite(real_engine, load_cases(CASES_FILE))
    assert summary["model"] is None  # o mock não tem nome de modelo
    assert summary["llm_calls"] >= summary["evaluated"]
    assert 0 <= summary["mean_seconds"] <= summary["max_seconds"]
    assert all(row["seconds"] >= 0 for row in summary["rows"])
    text = format_report(summary)
    assert "time per request: mean" in text and "time s" in text


def test_the_report_names_the_model_when_there_is_one(real_engine):
    real_engine.llm._model = "gemini-teste"
    text = format_report(run_suite(real_engine, load_cases(CASES_FILE)[:1]))
    assert "provider: mock (gemini-teste)" in text


def test_the_unknown_ingredient_case_loses_taco_coverage(real_engine):
    summary = run_suite(real_engine, load_cases(CASES_FILE))
    row = next(r for r in summary["rows"] if r["id"] == "unknown-ingredient-reported")
    assert row["metrics"]["taco_coverage"] is False and row["passed"] is False


def test_model_failures_and_out_of_scope_cases_become_error_rows(real_engine):
    out_of_scope = {
        "id": "off-topic",
        "request": {
            "recipe_text": "Instalar um programa",
            "equipment": "airfryer",
            "servings": 1,
            "goal": {"protein_g_per_serving": 30},
            "ingredients": [{"name": "notebook", "grams": 100}],
        },
    }
    summary = run_suite(real_engine, [out_of_scope])
    assert summary["errors"] == 1 and "TACO" in summary["rows"][0]["error"]

    real_engine.llm = _Broken()
    summary = run_suite(real_engine, load_cases(CASES_FILE))
    assert summary["evaluated"] == 0 and summary["errors"] == summary["cases"]
    assert summary["pass_rate"] == summary["mean_score"] == summary["mean_protein_error_pct"] == 0


def test_report_lists_each_case_with_its_result(real_engine):
    cases = load_cases(CASES_FILE)
    text = format_report(run_suite(real_engine, cases))
    assert text.startswith("ChefIA evaluation report") and "provider: mock" in text
    assert all(c["id"] in text for c in cases)
    assert "pass" in text and "fail" in text and "pass rate per metric" in text


def test_report_shows_errors(real_engine):
    real_engine.llm = _Broken()
    text = format_report(run_suite(real_engine, load_cases(CASES_FILE)[:1]))
    assert "ERROR: fora do ar" in text


@pytest.mark.parametrize("name", ["protein_goal", "taco_coverage"])
def test_metric_names_in_the_report_match_the_api(real_engine, name):
    assert name in format_report(run_suite(real_engine, load_cases(CASES_FILE)))

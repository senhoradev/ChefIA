# Evaluation, quality metrics and domain alignment

## What is evaluated

Every recipe can be scored with `GET /recipes/{id}/evaluation`. The scores are calculated by code from the response, so no model judges another model. The same function (`evaluate_recipe` in `app/services/evaluation.py`) is used by the API, the web page and the offline suite.

| Metric | Score (0 to 1) | Passes when |
|---|---|---|
| `protein_goal` | `min(1, protein / goal)` | protein is at least 95% of the goal |
| `calorie_goal` | `1 - abs(difference) / goal` | calories are within 10% of the goal. Left out when there is no calorie goal |
| `taco_coverage` | ingredients found in TACO / all ingredients | at least 80% of the ingredients were found |
| `equipment_times` | `1 - 0.5` for each issue, `0` if no step has a time | the longest step is inside the manual's time range, and every oven temperature of 100 °C or more is inside the temperature range |
| `structure` | `1 - failed checks / 3` | at least 3 steps, every step up to 240 characters (short enough to be heard), and at least 1 ingredient |

The overall score is the weighted mean: protein 0.35, calories 0.15, TACO 0.20, equipment 0.20, structure 0.10. When there is no calorie goal, the other weights are rescaled. The overall result is `passed` only if **every** metric passed.

Manual ranges used by `equipment_times`: air fryer 10 to 28 min and 180 to 190 °C; pressure cooker 8 to 90 min. They come from `app/data/equipment_profiles.json`. Safety temperatures such as "74 °C in the center" are ignored because they are below 100 °C.

## Offline evaluation suite

`scripts/run_eval.py` runs the 6 cases of `app/data/eval_cases.json` (both equipments, with and without a calorie goal) through the real engine and TACO table, then prints pass rates.

```powershell
$env:PYTHONUTF8 = "1"
.\.venv\Scripts\python.exe scripts\run_eval.py --out docs\evidence\eval-report.txt
```

It uses the provider set in `.env`. To measure Gemini, set `LLM_PROVIDER=gemini` and `GEMINI_API_KEY`. To compare two versions of the prompt or two providers, run the suite twice and compare the reports.

### Result with the mock

From [`evidence/eval-report.txt`](evidence/eval-report.txt):

| Case | Equipment | Protein (got/goal) | Score | Result | Failed metric |
|---|---|---|---|---|---|
| stroganoff-pressure-cooker | pressure cooker | 44.9 / 45 | 0.97 | fail | calorie_goal |
| chicken-airfryer-no-calorie-goal | air fryer | 43.2 / 40 | 1.00 | pass | none |
| high-protein-airfryer | air fryer | 64 / 60 | 0.99 | pass | none |
| chicken-rice-pressure-cooker | pressure cooker | 34.4 / 35 | 0.96 | fail | calorie_goal |
| eggs-airfryer | air fryer | 41 / 40 | 0.99 | pass | none |
| beans-pressure-cooker | pressure cooker | 28.4 / 30 | 0.91 | fail | protein_goal, calorie_goal |

Overall: pass rate 50%, mean score 0.97, mean protein error 4.1%.

How to read it: the mock is a stand-in. It copies the ingredients and changes at most one item, so it does not try to reach the calorie goal, and it ignores the correction text. The failures show that the metrics detect a missed goal. They say nothing about Gemini. 
**Results with Gemini have not been measured yet.** See the next section.

### Running the suite with Gemini

The suite is ready for Gemini. It was tried on 2026-12-05 and Google refused the key in `.env` with `400 API_KEY_INVALID`, so no Gemini numbers exist yet. To run it:

1. Create a key in Google AI Studio and put it in `.env` as `GEMINI_API_KEY`.
2. Run, in PowerShell:

```powershell
$env:PYTHONUTF8 = "1"
$env:LLM_PROVIDER = "gemini"
.\.venv\Scripts\python.exe scripts\run_eval.py --out docs\evidence\eval-report-gemini.txt
```

It makes at most 12 model calls (6 cases, one correction each at most). Each request has a 60 s timeout. The report also shows the time per request and the number of model calls.

3. Fill in the comparison with the numbers from both reports:

| | Mock | Gemini |
|---|---|---|
| Pass rate (every metric) | 50% | [X] |
| Mean score | 0.97 | [X] |
| Mean protein error | 4.1% | [X] |
| Calorie goal pass rate | 40% | [X] |
| Equipment times pass rate | 100% | [X] |
| Mean time per request | about 0.01 s | [X] |

## Domain alignment

"Alignment" here means keeping the model inside the cooking domain and inside the equipment's limits. The model is a hosted API, so there is **no fine-tuning, no training data and no human feedback**. What exists:

| Technique | Where | Effect |
|---|---|---|
| System instruction | `SYSTEM_INSTRUCTION` in `app/services/llm.py` | Cooking only, ignore other topics, never invent nutrition values, stay inside the equipment ranges |
| Structured output | `response_schema=RecipeDraft` for Gemini | The answer must be a recipe JSON. A broken or empty answer becomes an error, not data |
| Equipment ranges in the prompt | `EquipmentCatalog.as_prompt_text` | The model sees the manual's times and temperatures |
| Correction loop | `RecipeEngine._generate` | A missed goal or a time or temperature outside the manual triggers one more request, with the real numbers as feedback. The better attempt is kept |
| Ingredient check | `OutOfScope` in `app/services/recipe_engine.py`, `POST /foods/check` | Every ingredient must exist in TACO. If one does not, the request is refused (422) before the model is called, and the user picks a suggestion or discards it. A food the model adds that is not in TACO is removed with a warning |
| Bounded conversation context | `MAX_CONTEXT_TURNS` | An adjustment sends the current recipe and the last 4 requests, not the whole history |

The code decides whether a recipe is acceptable. The model only gets a second chance.

## Limits

- Time and temperature are checked against the overall range of each manual, not one range per food. A wrong time for a specific food can still pass.
- The ingredient check is deterministic, but the free text (recipe description, adjustment requests) is only handled by the system instruction, which is not a guarantee.
- The 6 cases are a small sample. They detect regressions, not general quality.
- Nothing here judges taste, clarity of the text or cooking technique.

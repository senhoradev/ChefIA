# ChefIA

An API that adapts a recipe to a **protein (and calorie) goal per serving**, with cooking times calibrated for an **air fryer** or an **electric pressure cooker**. It can also read the steps aloud, for hands-free cooking.

**Core idea:** nutrition is calculated by code from the Brazilian TACO table. The AI only writes the recipe text and never invents numbers.

## Problem

Traditional recipes rarely hit a protein goal, and published cooking times are for stoves and ovens. People who train or track macros, and cook with an air fryer or pressure cooker, adapt recipes by trial and error and estimate nutrition by hand.

## Quick start (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/`. The default `.env` uses the **mock** AI and voice, so no API key is needed.

To use Gemini, set `LLM_PROVIDER=gemini` and/or `TTS_PROVIDER=gemini` and `GEMINI_API_KEY=...` in `.env`, then restart.

## API

| Method and path | What it does |
|---|---|
| `POST /recipes/adapt` | Adapt a recipe to the goal and equipment. Returns the recipe, nutrition, goal check and warnings |
| `GET /recipes/{id}` | Fetch a generated recipe |
| `POST /recipes/{id}/audio` | Generate the step-by-step as a WAV file |
| `GET /foods/search?q=` | Search the TACO table |
| `GET /equipment` | Cooking ranges per equipment |
| `GET /health` | App status and active providers (mock or Gemini) |

Example body for `POST /recipes/adapt`:

```json
{
  "recipe_text": "Creamy chicken stroganoff",
  "equipment": "pressure_cooker",
  "servings": 2,
  "goal": { "protein_g_per_serving": 45, "calories_kcal_per_serving": 300 },
  "ingredients": [
    { "name": "peito de frango cru", "grams": 400 },
    { "name": "cebola", "grams": 80 },
    { "name": "creme de leite", "grams": 100 }
  ]
}
```

## How data is handled

1. **Validate** with Pydantic (limits on goal, servings and ingredients). Invalid input returns 422 before any AI call.
2. **Match** each ingredient name to a TACO food with fuzzy text matching (minimum score 0.6). Items below the threshold are reported as unmatched and left out of the totals.
3. **Calculate** macros: `grams / 100 x value per 100 g`, summed and divided by servings.
4. **Ask the AI** for an adapted recipe, giving it the goal, the calculated macros and the equipment ranges.
5. **Recalculate** the macros of the AI's ingredient list and **check the goal**. If it is missed, the AI gets one correction request with the real numbers.
6. **Respond** with the recipe, the nutrition table, warnings and a disclaimer.

| Done by code | Done by the AI |
|---|---|
| Validation, food matching, all nutrition numbers, goal check | Substitutions, title, step-by-step text, speech (TTS) |

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m pytest --cov=app --cov-report=term-missing
```

55 tests pass in about 1.3 s with 100% line coverage, including 17 integration tests that run the real TACO data through HTTP, the engine and the AI clients. No test needs the network or an API key. Details and results: [`docs/testing.md`](docs/testing.md).

## Project layout

```
app/
  api/routes/        HTTP endpoints
  schemas/           Pydantic models (input, output, AI draft)
  services/          nutrition, equipment, llm, tts, recipe_engine
  data/              taco.csv, equipment_profiles.json
  static/            web interface (index.html), theme, generated audio
  dependencies.py    chooses mock or Gemini from .env
tests/               unit, API, resilience and integration tests
docs/                architecture, testing, evidence
```

## Presentation demo

The home page has a **"API por dentro"** button that opens an animated walkthrough of a real request (file, function and data at each step). It is isolated in `app/static/demo/`. To remove it, delete that folder and the `<script src="/static/demo/demo.js">` line at the end of `app/static/index.html`.

## Known limits and next steps

- The Gemini integration works but can be slow, so it is not production-ready. The mock is the default.
- Fuzzy matching sometimes picks the wrong food (for example "tomato purée" for "tomato"). Better matching and a user confirmation step are planned.
- Cooking times written by the AI are not yet validated against the equipment table.
- Recipes are kept in memory only. Next: a database, logging, authentication and rate limits.
- Nutrition values are estimates. This is not medical advice.

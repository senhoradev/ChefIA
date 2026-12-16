# ChefIA

An API that adapts a recipe to a **protein (and calorie) goal per serving**, with cooking times calibrated for an **air fryer** or an **electric pressure cooker**. It can also read the steps aloud, for hands-free cooking.

**Core idea:** nutrition is calculated by code from the Brazilian TACO table. The AI only writes the recipe text and never invents numbers. The TACO table is also stored in a **ChromaDB** vector base: a BERT model checks that free text is about food, and the closest foods are sent to the AI as context.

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

The first start downloads two models from Hugging Face (a multilingual BERT for the vectors and an NLI model, a few hundred MB each) and builds the ChromaDB base in `app/data/chroma/` (about 30 s, once). The server already answers while they load. To run without them, set `KNOWLEDGE_PROVIDER=off` and `NLI_PROVIDER=off`.

To use Gemini, set `LLM_PROVIDER=gemini` and/or `TTS_PROVIDER=gemini` and `GEMINI_API_KEY=...` in `.env`, then restart.

### Web interface

The interface is plain HTML and JavaScript (`app/static/index.html`), served by the API itself. Fill in the form to adapt a recipe. Below the result, the "Conversa e avaliação" window lets you keep adjusting it with text ("sem cebola", "troque o frango por peixe"); to change the protein or calorie goal, change the numbers in the form and adapt again, shows the conversation history and the quality evaluation, and each recipe shows its response time. The page only talks to the API over HTTP.

## API

| Method and path | What it does |
|---|---|
| `POST /recipes/adapt` | Adapt a recipe to the goal and equipment. Returns the recipe, nutrition, goal check and warnings |
| `GET /recipes/{id}` | Fetch a generated recipe |
| `POST /foods/check` | Check ingredients against TACO: the food found, or up to 2 suggestions when it does not exist (small typos like "tomat" are forgiven in the suggestions only) |
| `POST /recipes/{id}/audio` | Generate the step-by-step as a WAV file |
| `POST /recipes/{id}/refine` | Continue the conversation: adjust a recipe with a new request (`{"instruction": "sem cebola"}`). The goal stays the same unless a new `goal` is sent |
| `GET /recipes/{id}/history` | The chain of recipes and requests that led to this one |
| `GET /recipes/{id}/evaluation` | Quality metrics of a recipe: five calculated by code, plus NLI grounding |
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

## Architecture

Component map: who talks to whom. The orchestrator (`RecipeEngine`) coordinates the domain guard, the TACO table and its vector base, the equipment profiles, the AI clients and the evaluation. Mock or Gemini is chosen in `.env`.

```mermaid
flowchart LR
    C2["Web page (HTML + JS)<br/>or Swagger"] -->|"HTTP"| R["Routes<br/>api/routes"]
    R --> S["Schemas<br/>Pydantic validation"]
    S --> E["RecipeEngine<br/>(orchestrator + conversation)"]
    E --> G["DomainGuard<br/>layer 1 BERT, layer 2 Gemini"]
    G --> K["KnowledgeBase<br/>TACO in ChromaDB"]
    E --> K
    E --> F["FoodTable<br/>TACO CSV, 597 foods"]
    E --> Q["EquipmentCatalog<br/>JSON profiles"]
    E --> L["LLMClient<br/>Mock or Gemini"]
    L -->|"RecipeDraft JSON"| E
    E --> V["Evaluation<br/>metrics by code + NLI"]
    E --> T["TTSClient<br/>Mock or Gemini TTS"]
    T -->|"WAV file"| R
```

Request flow for `POST /recipes/adapt` and `POST /recipes/{id}/refine`: in what order things happen, including the domain guard, the ingredient check and the one-time correction.

```mermaid
flowchart TD
    A["POST /recipes/adapt<br/>or /recipes/{id}/refine"] --> B{"Valid?<br/>Pydantic"}
    B -->|no| X["422: nothing else runs"]
    B -->|yes| L1{"Layer 1: text close to<br/>a TACO food? (BERT + ChromaDB)"}
    L1 -->|no| Z["422: off topic"]
    L1 -->|yes| L2{"Layer 2: model says<br/>it is about food?"}
    L2 -->|no| Z
    L2 -->|yes| C["Match ingredients and<br/>calculate base macros (TACO)"]
    C --> K{"Every ingredient<br/>in TACO?"}
    K -->|no| Y["422: pick a TACO suggestion<br/>or discard the ingredient"]
    K -->|yes| R["Search the closest TACO foods<br/>in ChromaDB (context)"]
    R --> D["Build prompt: domain rules, request, goal, macros,<br/>equipment, context, conversation, ethics"]
    D --> E["LLM writes the recipe<br/>Mock or Gemini"]
    E --> F["Recalculate macros (TACO)<br/>check goal and equipment ranges"]
    F --> G{"Goal and ranges ok?"}
    G -->|"no, first try"| E
    G -->|"yes, or already retried"| H[("Store in memory")]
    H --> J["RecipeResponse<br/>nutrition + warnings"]
```

More detail (layers, responsibilities, design decisions): [`docs/architecture.md`](docs/architecture.md).

## How data is handled

1. **Validate** with Pydantic (limits on goal, servings and ingredients). Invalid input returns 422 before any AI call.
2. **Domain guard** on the free text (the recipe description, or the new request when adjusting). Layer 1: the text becomes a vector (multilingual BERT) and is compared with the TACO foods in ChromaDB; if even the closest food is too far, the request is refused with 422. Layer 2: the model is asked to answer only `{"resposta": "sim"}` or `{"resposta": "não"}`. The mock always says yes, so without Gemini only layer 1 is active.
3. **Match** each ingredient name to a TACO food with fuzzy text matching (minimum score 0.6). **Every ingredient must exist in TACO.** If one does not, the request is refused with 422 and the AI is never called. The web page checks first (`POST /foods/check`) and offers up to 2 TACO suggestions or the option to discard the ingredient. A food the AI adds on its own that is not in TACO is removed from the recipe, with a warning.
4. **Calculate** macros: `grams / 100 x value per 100 g`, summed and divided by servings.
5. **Search the context:** the 6 TACO foods closest to the request in ChromaDB (only those within a distance limit) go into the prompt, to guide substitutions. They are shown under the recipe.
6. **Ask the AI** for an adapted recipe. The prompt has labelled parts: domain rules, the request, the goal, the calculated macros, the equipment ranges, the ChromaDB context, the conversation (current recipe and last 4 requests) and ethical rules (no diagnosis, no diet for diseases, refer to a nutritionist or doctor).
7. **Recalculate** the macros of the AI's ingredient list and **check the goal and the equipment ranges** (cooking time, oven temperature). If either is missed, the AI gets one correction request with the real numbers. Problems that remain become warnings.
8. **Respond** with the recipe, the nutrition table, warnings, the context used and a disclaimer. Quality metrics are available on `GET /recipes/{id}/evaluation`.

| Done by code | Done by the AI |
|---|---|
| Validation, domain guard layer 1 (local BERT), food matching, context search, all nutrition numbers, goal and equipment checks, quality metrics (NLI runs locally), conversation history | Domain guard layer 2, substitutions, title, step-by-step text, speech (TTS) |

## Evaluation and domain alignment

- **Quality metrics:** protein goal, calorie goal, TACO coverage, cooking times and temperatures against the manuals, and recipe structure are calculated by code. A sixth metric, **grounding**, uses a local NLI model to check whether each substitution reason is supported by the TACO rows of the two foods. Each metric has a score from 0 to 1 and a pass or fail, plus an overall score.
- **Offline suite:** `scripts/run_eval.py` runs 6 fixed cases through the engine and reports pass rates, so providers or prompts can be compared on the same requests. The mock result is in [`docs/evidence/eval-report.txt`](docs/evidence/eval-report.txt).
- **Case suite (26 cases):** `scripts/run_rag_eval.py` runs the cases in `app/data/rag_cases.json`: recipes that should be answered (with a reference answer for **BERTScore**), recipes with a food that is not in TACO, and off-topic texts. It reports whether the system answered or refused correctly, which layer refused, the BERTScore and the NLI grounding. The mock result is in [`docs/evidence/rag-eval-report.txt`](docs/evidence/rag-eval-report.txt).
- **Domain alignment:** there is no fine-tuning (the model is a hosted API). The model is aligned to cooking by the domain guard, the system instruction, the structured JSON output, the equipment ranges and TACO context in the prompt, the correction loop and the ingredient check.

Details and limits: [`docs/evaluation.md`](docs/evaluation.md). User acceptance scenarios: [`docs/acceptance-tests.md`](docs/acceptance-tests.md).

## Latency

Every Gemini call has a timeout (60 s). The local models are loaded in the background when the server starts, so the domain guard and the context search add about 20 ms each. Each recipe reports the time of each stage in `timings`, and every response has a `Server-Timing` header. Identical prompts are answered from a cache, the audio is generated once, and the automatic correction is skipped when the first answer already took longer than 25 s. `scripts/measure_latency.py` measures it. Details and numbers: [`docs/performance.md`](docs/performance.md).

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m pytest --cov=app --cov-report=term-missing
```

256 tests pass in about 17 s with 100% line coverage of `app/`. They include 17 integration tests that run the real TACO data through HTTP, the engine and the AI clients and 11 user acceptance scenarios. ChromaDB runs for real in the tests, with a simple word vector in place of BERT. No test needs the network, an API key or a model download. Details and results: [`docs/testing.md`](docs/testing.md).

## Project layout

```
app/
  api/routes/        HTTP endpoints
  schemas/           Pydantic models (input, output, AI draft)
  services/          nutrition, knowledge (ChromaDB), guard, nli, equipment, llm, tts,
                     recipe_engine, evaluation, eval_suite, rag_eval
  data/              taco.csv, equipment_profiles.json, eval_cases.json, rag_cases.json
                     (chroma/ is the vector base, built on first use and not versioned)
  static/            web interface (index.html), theme, generated audio
  dependencies.py    chooses mock or Gemini from .env
scripts/             run_eval.py (evaluation suite), run_rag_eval.py (case suite with BERTScore and NLI),
                     measure_latency.py (latency report)
tests/               unit, API, resilience, integration and acceptance tests
docs/                architecture, evaluation, performance, testing, acceptance tests, evidence
```

## Presentation demo

The home page has a **"API por dentro"** button that opens an animated walkthrough of a real request (file, function and data at each step). It is isolated in `app/static/demo/`. To remove it, delete that folder and the `<script src="/static/demo/demo.js">` line at the end of `app/static/index.html`.

## Known limits and next steps

- Gemini can be slow. Every call has a timeout and the time of each stage is measured. One manual request with Gemini took 26.9 s for one model call, so the correction was skipped. The suites have not been run with Gemini yet.
- Fuzzy matching sometimes picks the wrong food (for example "tomato purée" for "tomato"). Better matching and a user confirmation step are planned.
- Cooking time and temperature checks use the overall range of each manual, not one range per food, so a wrong time for a specific food can still pass.
- The domain guard is not perfect. Layer 1 only refuses text that is clearly far from every food (some off-topic texts are closer to TACO than some real cooking requests), so layer 2 (Gemini) is needed for the rest. With the mock, 2 of the 6 off-topic cases pass.
- The vector base only holds TACO foods, so the context helps with substitutions but has no cooking technique or equipment manual text.
- The NLI model judges text, not numbers. Its premise is written by code from the TACO rows as comparison sentences ("X has less fat than Y"). Reasons about things TACO does not have (creaminess, saturated fat) come out as "unrelated".
- BERTScore compares wording with a reference written by hand. Two good recipes can score differently, so it is useful to compare versions, not as an absolute quality score.
- Recipes and conversations are kept in memory only. Next: a database, logging, authentication and rate limits.
- Nutrition values are estimates. This is not medical advice.

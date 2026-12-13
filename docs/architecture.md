# ChefIA: architecture map

ChefIA is a small layered API. The rule that shapes everything: **code owns the numbers, the AI only writes text.**

## Component map (who talks to whom)

```mermaid
flowchart LR
    C2["Web page (static/index.html)<br/>HTML + JS, or Swagger"] -->|"HTTP"| R["Routes<br/>api/routes"]
    R --> S["Schemas<br/>Pydantic validation"]
    S --> E["RecipeEngine<br/>(orchestrator + conversation)"]
    E --> F["FoodTable<br/>TACO CSV, 597 foods"]
    E --> Q["EquipmentCatalog<br/>JSON profiles"]
    E --> L["LLMClient<br/>Mock or Gemini"]
    L -->|"RecipeDraft JSON"| E
    E --> V["Evaluation<br/>metrics calculated by code"]
    E --> T["TTSClient<br/>Mock or Gemini TTS"]
    T -->|"WAV file"| R
```

## Layers

| Layer | Files | Responsibility |
|---|---|---|
| Interface | `app/static/index.html`, `/docs` (Swagger) | Plain HTML and JavaScript. Collect input, show the recipe, nutrition bars, audio player, the conversation (adjust and history), the evaluation and the response time |
| Routes | `app/api/routes/` | HTTP only: status codes, error mapping (`LLMError`/`TTSError` become 502, unknown id becomes 404, `OutOfScope` becomes 422) |
| Schemas | `app/schemas/recipe.py` | Input limits and response contracts. Also generate the OpenAPI docs |
| Orchestrator | `app/services/recipe_engine.py` | The pipeline, the scope check, the goal and equipment checks, the correction retry, the conversation chain and bounded context, the audio script |
| Nutrition | `app/services/nutrition.py` | Fuzzy search in TACO and deterministic macro maths |
| Equipment | `app/services/equipment.py` | Time and temperature ranges per equipment, text injected in the prompt, bounds used by the checks |
| Evaluation | `app/services/evaluation.py`, `app/services/eval_suite.py` | Quality metrics of a recipe, and the offline suite that runs fixed cases |
| LLM | `app/services/llm.py` | Prompt building (with conversation context), `MockLLMClient`, `GeminiLLMClient` (retry, fallback model) |
| TTS | `app/services/tts.py` | `MockTTSClient`, `GeminiTTSClient` (raw PCM to WAV) |
| Wiring | `app/dependencies.py`, `app/config.py` | `.env` chooses mock or Gemini once, at startup |

## Request flow: `POST /recipes/adapt` and `POST /recipes/{id}/refine` (in what order)

```mermaid
flowchart TD
    A["POST /recipes/adapt<br/>or /recipes/{id}/refine"] --> B{"Valid?<br/>Pydantic"}
    B -->|no| X["422: nothing else runs"]
    B -->|yes| C["Match ingredients and<br/>calculate base macros (TACO)"]
    C --> K{"Every ingredient<br/>in TACO?"}
    K -->|no| Y["422: pick a TACO suggestion<br/>or discard the ingredient"]
    K -->|yes| D["Build prompt: goal, macros, equipment ranges<br/>(+ recent conversation on refine)"]
    D --> E["LLM writes the recipe<br/>Mock or Gemini"]
    E --> F["Recalculate macros (TACO)<br/>check goal and equipment ranges"]
    F --> G{"Goal and ranges ok?"}
    G -->|"no, first try"| E
    G -->|"yes, or already retried"| H[("Store in memory")]
    H --> J["RecipeResponse<br/>nutrition + warnings"]
```

1. **Validate** the body (protein 10-100 g, calories 150-1500, 1-12 servings, 1-30 ingredients). Bad data returns 422 and nothing else runs.
2. **Match** each ingredient to a TACO food (text similarity, minimum score 0.6) and **calculate** the base macros: `grams / 100 x value per 100 g`.
3. **Ingredient check:** every ingredient must be in TACO. If one is not, refuse with 422 and the model is never called. The web page calls `POST /foods/check` first and lets the user choose one of up to 2 TACO suggestions or discard the ingredient.
4. **Build the prompt** with the goal, the base macros and the equipment ranges. For `refine`, it also carries the current recipe and the last 4 requests of the conversation.
5. The **LLM** returns a `RecipeDraft` JSON: final ingredients, substitutions, steps.
6. **Remove** any food the model added that is not in TACO (with a warning). **Recalculate** the macros of the final ingredient list with TACO and **check the goal** (protein within 5%, calories within 10%) and the **equipment ranges** (main cooking time, oven temperature).
7. If either check fails, **ask the LLM once more** with the real numbers and the problems as feedback. Keep the attempt with fewer equipment problems and the closest protein.
8. Store the recipe in memory, linked to its parent when it is an adjustment, and return it with the nutrition table, warnings and a legal disclaimer.

`GET /recipes/{id}/history` walks the parent links. `GET /recipes/{id}/evaluation` scores the stored recipe with the metrics described in [`evaluation.md`](evaluation.md).

## Who is responsible for what

| The code | The AI |
|---|---|
| Validates input | Chooses substitutions and explains why |
| Finds foods in TACO | Writes the title and the step-by-step |
| Calculates every nutrition number | Never writes calories or protein values |
| Checks the goal and the equipment ranges, and warns | Receives the numbers and corrections as text |
| Refuses a request with no known food | Speaks the steps (TTS) |
| Rejects an empty or broken AI answer | |
| Scores the recipe and keeps the conversation history | |

## Design decisions

- **Isolated providers.** `LLMClient` and `TTSClient` are `Protocol`s. Tests and demos use mocks, production uses Gemini, and `.env` picks one.
- **Structured output.** Gemini is asked for JSON matching `RecipeDraft`. An invalid answer becomes an error, not bad data.
- **Resilience.** 503/429 from Gemini are retried with backoff, then a fallback model is tried.
- **Local data.** TACO is a CSV in the repo: no rate limits, Brazilian foods, same result every time.
- **Latency under control.** Every model call has a timeout, every recipe carries its stage timings, identical prompts hit a cache, and the correction is skipped when the first answer was already slow.
- **Thin interface.** The web page has no business logic. It calls the same HTTP API as any client, so the API stays the single place where numbers and rules live.
- **Bounded conversation.** The engine keeps recipes linked by `parent_id`. Only the last 4 requests go into a prompt, so the cost and the risk of drift do not grow with the conversation.
- **Evaluation by code.** Quality metrics never call a model. The same function serves the API, the screen and the offline suite.

## Known limits and next steps

- Fuzzy matching sometimes picks the wrong food (for example "tomato purée" for "tomato").
- Cooking time and temperature are checked against the overall range of each manual, not one range per food.
- Ingredients are checked against TACO, but the free text (recipe description, adjustment requests) relies on the system instruction.
- Recipes and conversations live in memory only (lost on restart). A database is the next step, with logging and authentication.
- Gemini calls can be slow. There is a timeout, a cache and a budget for the correction, but no streaming yet. See [`performance.md`](performance.md).

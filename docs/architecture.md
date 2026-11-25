# ChefIA: architecture map

ChefIA is a small layered API. The rule that shapes everything: **code owns the numbers, the AI only writes text.**

## Component map (who talks to whom)

```mermaid
flowchart LR
    UI["Browser UI<br/>(static/index.html) or Swagger"] -->|"POST /recipes/adapt"| R["Routes<br/>api/routes"]
    R --> S["Schemas<br/>Pydantic validation"]
    S --> E["RecipeEngine<br/>(orchestrator)"]
    E --> F["FoodTable<br/>TACO CSV, 597 foods"]
    E --> Q["EquipmentCatalog<br/>JSON profiles"]
    E --> L["LLMClient<br/>Mock or Gemini"]
    L -->|"RecipeDraft JSON"| E
    E -->|"RecipeResponse"| UI
    UI -->|"POST /recipes/{id}/audio"| E
    E --> T["TTSClient<br/>Mock or Gemini TTS"]
    T -->|"WAV file"| UI
```

## Layers

| Layer | Files | Responsibility |
|---|---|---|
| Interface | `app/static/index.html`, `/docs` (Swagger) | Collect input, show the recipe, nutrition bars and audio player |
| Routes | `app/api/routes/` | HTTP only: status codes, error mapping (`LLMError`/`TTSError` become 502, unknown id becomes 404) |
| Schemas | `app/schemas/recipe.py` | Input limits and response contracts. Also generate the OpenAPI docs |
| Orchestrator | `app/services/recipe_engine.py` | The pipeline, the goal check, the correction retry, the audio script |
| Nutrition | `app/services/nutrition.py` | Fuzzy search in TACO and deterministic macro maths |
| Equipment | `app/services/equipment.py` | Time and temperature ranges per equipment, text injected in the prompt |
| LLM | `app/services/llm.py` | Prompt building, `MockLLMClient`, `GeminiLLMClient` (retry, fallback model) |
| TTS | `app/services/tts.py` | `MockTTSClient`, `GeminiTTSClient` (raw PCM to WAV) |
| Wiring | `app/dependencies.py`, `app/config.py` | `.env` chooses mock or Gemini once, at startup |

## Request flow: `POST /recipes/adapt` (in what order)

```mermaid
flowchart TD
    A["POST /recipes/adapt"] --> B{"Valid?<br/>Pydantic"}
    B -->|no| X["422: nothing else runs"]
    B -->|yes| C["Match ingredients and<br/>calculate base macros (TACO)"]
    C --> D["Build prompt<br/>goal + macros + equipment ranges"]
    D --> E["LLM writes the recipe<br/>Mock or Gemini"]
    E --> F["Recalculate macros (TACO)<br/>and check the goal"]
    F --> G{"Goal met?"}
    G -->|"no, first try"| E
    G -->|"yes, or already retried"| H[("Store in memory")]
    H --> J["RecipeResponse<br/>nutrition + warnings"]
```

1. **Validate** the body (protein 10-100 g, calories 150-1500, 1-12 servings, 1-30 ingredients). Bad data returns 422 and nothing else runs.
2. **Match** each ingredient to a TACO food (text similarity, minimum score 0.6) and **calculate** the base macros: `grams / 100 x value per 100 g`.
3. **Build the prompt** with the goal, the base macros and the equipment ranges.
4. The **LLM** returns a `RecipeDraft` JSON: final ingredients, substitutions, steps.
5. **Recalculate** the macros of the final ingredient list with TACO and **check the goal** (protein within 5%, calories within 10%).
6. If the goal is missed, **ask the LLM once more** with the real numbers as feedback and keep the closest attempt.
7. Store the recipe in memory and return it with the nutrition table, warnings and a legal disclaimer.

## Who is responsible for what

| The code | The AI |
|---|---|
| Validates input | Chooses substitutions and explains why |
| Finds foods in TACO | Writes the title and the step-by-step |
| Calculates every nutrition number | Never writes calories or protein values |
| Checks the goal and warns | Receives the numbers and corrections as text |
| Rejects an empty or broken AI answer | Speaks the steps (TTS) |

## Design decisions

- **Isolated providers.** `LLMClient` and `TTSClient` are `Protocol`s. Tests and demos use mocks, production uses Gemini, and `.env` picks one.
- **Structured output.** Gemini is asked for JSON matching `RecipeDraft`. An invalid answer becomes an error, not bad data.
- **Resilience.** 503/429 from Gemini are retried with backoff, then a fallback model is tried.
- **Local data.** TACO is a CSV in the repo: no rate limits, Brazilian foods, same result every time.

## Known limits and next steps

- Fuzzy matching sometimes picks the wrong food (for example "tomato purée" for "tomato").
- Cooking times written by the AI are not validated against the equipment table yet.
- Recipes live in memory only (lost on restart). A database is the next step, with logging and authentication.
- Gemini calls can be slow. Timeouts and streaming are planned.

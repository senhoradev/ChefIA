# ChefIA: architecture map

ChefIA is a small layered API. The rule that shapes everything: **code owns the numbers, the AI only writes text.** The TACO table lives twice: as a CSV for the numbers, and as vectors in ChromaDB for meaning (domain guard, prompt context).

## Component map (who talks to whom)

```mermaid
flowchart LR
    C2["Web page (static/index.html)<br/>HTML + JS, or Swagger"] -->|"HTTP"| R["Routes<br/>api/routes"]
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

## Layers

| Layer | Files | Responsibility |
|---|---|---|
| Interface | `app/static/index.html`, `/docs` (Swagger) | Plain HTML and JavaScript. Collect input, show the recipe, nutrition bars, audio player, the conversation (adjust and history), the evaluation and the response time |
| Routes | `app/api/routes/` | HTTP only: status codes, error mapping (`LLMError`/`TTSError` become 502, unknown id becomes 404, `OutOfScope` becomes 422) |
| Schemas | `app/schemas/recipe.py` | Input limits and response contracts. Also generate the OpenAPI docs |
| Orchestrator | `app/services/recipe_engine.py` | The pipeline, the domain guard and ingredient check, the context search, the goal and equipment checks, the correction retry, the conversation chain and bounded context, the audio script, the model warm-up |
| Nutrition | `app/services/nutrition.py` | Fuzzy search in TACO and deterministic macro maths |
| Knowledge base | `app/services/knowledge.py` | TACO in ChromaDB: one document per food (name, category, values per 100 g), vectors from a multilingual BERT (`paraphrase-multilingual-MiniLM-L12-v2`), cosine distance. Built on first use in `app/data/chroma/` and rebuilt when the table or the model changes |
| Domain guard | `app/services/guard.py` | Layer 1: distance from the text to the closest TACO food. Layer 2: yes or no from the model in JSON, cached per text |
| NLI | `app/services/nli.py` | Local NLI model (`mDeBERTa-v3-base-xnli-multilingual-nli-2mil7`, loaded in float32) that says whether a premise supports, contradicts or says nothing about a sentence |
| Equipment | `app/services/equipment.py` | Time and temperature ranges per equipment, text injected in the prompt, bounds used by the checks |
| Evaluation | `app/services/evaluation.py`, `app/services/eval_suite.py`, `app/services/rag_eval.py` | Quality metrics of a recipe (including NLI grounding), the offline suite of 6 cases and the case suite with BERTScore |
| LLM | `app/services/llm.py` | Prompt template (domain rules, request, context, conversation, ethics), domain question, `MockLLMClient`, `GeminiLLMClient` (retry, fallback model) |
| TTS | `app/services/tts.py` | `MockTTSClient`, `GeminiTTSClient` (raw PCM to WAV) |
| Wiring | `app/dependencies.py`, `app/config.py`, `app/main.py` | `.env` chooses mock or Gemini and turns the knowledge base and NLI on or off. The local models are warmed up in a background thread when the server starts |

## Request flow: `POST /recipes/adapt` and `POST /recipes/{id}/refine` (in what order)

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

1. **Validate** the body (protein 10-100 g, calories 150-1500, 1-12 servings, 1-30 ingredients). Bad data returns 422 and nothing else runs.
2. **Domain guard** on the free text: the recipe description, or the new request on `refine`. Layer 1 refuses with 422 if the closest TACO food in ChromaDB is farther than `DOMAIN_MAX_DISTANCE` (0.85). Layer 2 asks the model for `{"resposta": "sim"}` or `{"resposta": "não"}` and refuses on "não". The response says which layer refused (`"layer": "bert"`, `"gemini"` or `"taco"`).
3. **Match** each ingredient to a TACO food (text similarity, minimum score 0.6) and **calculate** the base macros: `grams / 100 x value per 100 g`.
4. **Ingredient check:** every ingredient must be in TACO. If one is not, refuse with 422 and the model is never called. The web page calls `POST /foods/check` first and lets the user choose one of up to 2 TACO suggestions or discard the ingredient.
5. **Context:** search ChromaDB with the request text plus the ingredient names. Up to 6 foods within `CONTEXT_MAX_DISTANCE` (0.6) go into the prompt and into the response (`context`).
6. **Build the prompt** in labelled parts: domain rules, the request, the goal and base macros, the equipment ranges, the ChromaDB context, the conversation (current recipe and the last 4 requests, on `refine`) and the ethical rules.
7. The **LLM** returns a `RecipeDraft` JSON: final ingredients, substitutions, steps.
8. **Remove** any food the model added that is not in TACO (with a warning). **Recalculate** the macros of the final ingredient list with TACO and **check the goal** (protein within 5%, calories within 10%) and the **equipment ranges** (main cooking time, oven temperature).
9. If either check fails, **ask the LLM once more** with the real numbers and the problems as feedback. Keep the attempt with fewer equipment problems and the closest protein.
10. Store the recipe in memory, linked to its parent when it is an adjustment, and return it with the nutrition table, warnings, the context used and a legal disclaimer.

`GET /recipes/{id}/history` walks the parent links. `GET /recipes/{id}/evaluation` scores the stored recipe with the metrics described in [`evaluation.md`](evaluation.md).

## Who is responsible for what

| The code | The AI |
|---|---|
| Validates input | Chooses substitutions and explains why |
| Finds foods in TACO | Writes the title and the step-by-step |
| Calculates every nutrition number | Never writes calories or protein values |
| Checks the goal and the equipment ranges, and warns | Receives the numbers and corrections as text |
| Refuses off-topic text (layer 1) and unknown ingredients | Says whether a text is on topic (layer 2) |
| Finds the closest TACO foods for the prompt | Speaks the steps (TTS) |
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
- **Evaluation by code, plus one local model.** Five quality metrics are plain code. Grounding uses a local NLI model, never Gemini, so a model is not graded by the same kind of model it is checking. The same function serves the API, the screen and the suites.
- **Two meanings of TACO.** The CSV gives exact numbers; ChromaDB gives similar meaning. Vectors decide what is on topic and what goes into the context, never a nutrition value.
- **Layered guard.** The cheap local check runs first and only refuses clear cases. The model check handles the rest, so a real cooking request is rarely refused by a fixed threshold.

## Known limits and next steps

- Fuzzy matching sometimes picks the wrong food (for example "tomato purée" for "tomato").
- Cooking time and temperature are checked against the overall range of each manual, not one range per food.
- Layer 1 of the guard cannot separate every case (some off-topic texts are closer to TACO than some cooking requests), so off-topic text that is not clearly far relies on layer 2, which needs Gemini.
- Recipes and conversations live in memory only (lost on restart). A database is the next step, with logging and authentication.
- Gemini calls can be slow. There is a timeout, a cache and a budget for the correction, but no streaming yet. See [`performance.md`](performance.md).

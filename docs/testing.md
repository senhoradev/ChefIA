# Testing and proof of execution

## Summary

| Item | Result |
|---|---|
| Tests | **254 passed, 0 failed** (about 17 s) |
| Line coverage of `app/` | **100%** (1288 statements, 0 missed) |
| Integration tests | **17**, using the real TACO data (597 foods) |
| User acceptance scenarios | **11 tests** for UA-01 to UA-10, see [`acceptance-tests.md`](acceptance-tests.md) |
| Needs network, API key or model download | No. Gemini is faked; ChromaDB runs for real with a simple word vector in place of BERT; the NLI and BERTScore models are faked |
| Live smoke run (real server + HTTP) | 6 requests, all returned the expected status. Recorded before the conversation and evaluation endpoints were added |
| Offline evaluation suite | 6 cases with the mock, see [`evaluation.md`](evaluation.md) |
| Case suite (guard, ChromaDB, BERTScore, NLI) | 26 cases with the mock and the real local models: 24/26 correct decisions, see [`evaluation.md`](evaluation.md) |

Coverage measures which lines ran, not whether the assertions are good enough. It is a floor, not proof of correctness.

## How to reproduce

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m pytest tests/test_integration.py -v
.\.venv\Scripts\python.exe -m pytest tests/test_acceptance.py -v
.\.venv\Scripts\python.exe -m pytest --cov=app --cov-report=term-missing
.\.venv\Scripts\python.exe scripts\run_eval.py --out docs\evidence\eval-report.txt
.\.venv\Scripts\python.exe scripts\run_rag_eval.py --out docs\evidence\rag-eval-report.txt
.\.venv\Scripts\python.exe scripts\measure_latency.py --passes 2
```

## Evidence files

| File | What it shows |
|---|---|
| [`evidence/pytest-output.txt`](evidence/pytest-output.txt) | Verbose run of all 254 tests, each marked PASSED |
| [`evidence/integration-output.txt`](evidence/integration-output.txt) | Only the 17 integration tests |
| [`evidence/acceptance-output.txt`](evidence/acceptance-output.txt) | Only the 11 acceptance tests |
| [`evidence/coverage.txt`](evidence/coverage.txt) | Coverage per file, 100% total |
| [`evidence/eval-report.txt`](evidence/eval-report.txt) | Report of the offline evaluation suite with the mock |
| [`evidence/rag-eval-report.txt`](evidence/rag-eval-report.txt) | Case suite with the real guard, ChromaDB, BERTScore and NLI, and the mock as text model |
| [`evidence/latency-report.txt`](evidence/latency-report.txt) | Latency per stage, cache and correction budget, see [`performance.md`](performance.md) |
| [`evidence/smoke-run.txt`](evidence/smoke-run.txt) | `curl` calls against a running `uvicorn` server, with real responses |

## Test layers

| File | Tests | Layer | What it checks |
|---|---|---|---|
| `tests/test_nutrition.py` | 12 | Unit | Text normalisation, TACO value parsing (`Tr`, `NA`, `*`), fuzzy search, macro maths, unmatched items |
| `tests/test_equipment.py` | 4 | Unit | Equipment catalog, notes, prompt text with time ranges |
| `tests/test_llm.py` | 2 | Unit | Prompt contents, mock AI substitution |
| `tests/test_api.py` | 18 | API | Endpoints through `TestClient` with a small fixed food table: values, 422, 404, WAV file, Swagger, theme, page with conversation and evaluation |
| `tests/test_resilience.py` | 7 | Component | Gemini client with a fake SDK (retry on 503, fallback model, non-retryable errors) and the engine's correction loop |
| `tests/test_integration.py` | 17 | **Integration** | Real TACO data and several layers at once, see below |
| `tests/test_evaluation.py` | 17 | Unit | Manual ranges, equipment issues (time, temperature, safety temperature), each quality metric and its score |
| `tests/test_conversation.py` | 26 | API and component | Refine, history, bounded context (last 4 requests), prompt with conversation, ingredient check, correction for equipment issues, evaluation endpoint |
| `tests/test_eval_suite.py` | 12 | Integration | The 6 evaluation cases on the real TACO table, determinism, error rows, report text |
| `tests/test_ingredient_check.py` | 13 | API and component | `POST /foods/check` (found, up to 2 suggestions, nothing to suggest), adapt refusing unknown ingredients, the chosen suggestion working, foods the model adds that are not in TACO, retry feedback |
| `tests/test_typos.py` | 24 | Unit and API | Matching rules: typo tolerance in suggestions only, preparation words ignored ("alho picado"), cooking state kept (a fried food is not a grilled one), egg yolk only when asked, non-food words match nothing |
| `tests/test_knowledge.py` | 16 | Component | TACO in a real ChromaDB (word vector instead of BERT): nearest food, distances, lazy loading, base rebuilt when the model or a food changes, TACO category repair, model warm-up at startup |
| `tests/test_guard.py` | 23 | Component and API | Layer 1 and layer 2 of the domain guard, cache of the model's answers, refusal with the layer in the 422 body, refine checks the new request, ChromaDB context in the prompt, prompt sections (domain, ethics), NLI grounding (supported, contradicted, skipped), Gemini domain question with a fake SDK |
| `tests/test_rag_eval.py` | 16 | Component and integration | Case suite: answer, refusal by layer, model error, BERTScore only for answered cases, report text, the case file (mix of categories, `no_answer` cases are exactly those with a food outside TACO), wiring from `.env` |
| `tests/test_acceptance.py` | 11 | **Acceptance** | UA-01 to UA-10 as a user would do them, see [`acceptance-tests.md`](acceptance-tests.md) |
| `tests/test_latency.py` | 21 | Component | Timings in the response, `Server-Timing` header, answer cache (hits, copies, size, off), correction budget, audio generated once, Gemini timeouts, latency report |
| `tests/test_demo_snippets.py` | 15 | Guard | Every code snippet of the presentation demo still matches its source file at the stated line |

## Integration tests in detail

These tests use the real `taco.csv` and the real equipment profiles, and go through HTTP, FastAPI, Pydantic, the engine, TACO, an AI client and a TTS client. Only the outside world is replaced.

### Real data through the whole pipeline
| Test | What it proves |
|---|---|
| `test_real_taco_table_loads_all_foods` | The CSV loads all 597 foods (BOM handled) |
| `test_adapt_numbers_match_the_taco_csv` | Every protein number in the response can be recomputed independently from the CSV rows |
| `test_full_flow_adapt_get_audio` | `adapt`, then `GET`, then `audio` over HTTP. The WAV is 24 kHz mono and the URL is stored on the recipe |
| `test_unknown_ingredient_is_refused_not_invented` | An unknown ingredient makes the request fail with 422 and the ingredient is named |
| `test_airfryer_flow_uses_airfryer_profile` | The airfryer profile reaches the response (label and 190 °C steps) |

### Goal check and correction loop
| Test | What it proves |
|---|---|
| `test_goal_correction_loop_over_http` | A first answer below the goal triggers one correction request with feedback text, and the better answer is returned |
| `test_failed_correction_keeps_the_first_attempt` | If the correction call fails, the first answer is kept and a protein warning is returned |

### Errors become the right HTTP status
| Test | What it proves |
|---|---|
| `test_validation_error_never_reaches_the_llm` | An invalid goal returns 422 and the AI is never called |
| `test_llm_failure_becomes_502` | An AI failure returns 502 with the message |
| `test_empty_model_answer_is_rejected_with_502` | An AI answer with no ingredients or steps is rejected, not shown |
| `test_tts_failure_becomes_502` | A voice failure returns 502 |
| `test_unknown_recipe_returns_404` | An unknown recipe id returns 404 |

### Provider selection and Gemini clients
| Test | What it proves |
|---|---|
| `test_default_providers_are_mock` | With no settings, the engine uses the mock AI and voice |
| `test_gemini_provider_requires_an_api_key` | `LLM_PROVIDER=gemini` without a key fails with a clear message |
| `test_gemini_providers_are_selected_when_configured` | With a key, the Gemini AI and TTS clients are wired in |
| `test_gemini_tts_wraps_raw_pcm_into_a_valid_wav` | Raw PCM from Gemini becomes a valid 24 kHz, mono, 16-bit WAV |
| `test_gemini_tts_errors_are_wrapped` | SDK errors become `TTSError` |

## Live smoke run

[`evidence/smoke-run.txt`](evidence/smoke-run.txt) was recorded against a real `uvicorn` process with the mock AI and voice:

| Request | Result |
|---|---|
| `GET /health` | 200, 597 foods loaded |
| `GET /foods/search?q=frango` | 200, ranked TACO matches with macros |
| `POST /recipes/adapt` (valid) | 200, 44.9 g protein per serving from TACO, goal check and warnings |
| `POST /recipes/{id}/audio` then `GET` the file | 200, `audio/wav`, 67 KB |
| `POST /recipes/adapt` (protein goal 500 g) | 422, `Input should be less than or equal to 100` |
| `GET /recipes/does-not-exist` | 404 |

## What is not covered

- **Real Gemini calls are not part of the automated suite.** They need network access, a key and quota, and the answers are not repeatable. They were exercised by hand during development. Retry, fallback, JSON parsing and PCM conversion are tested with fake SDK objects instead.
- **Answer quality.** The tests check that the numbers and the flow are right, not whether a recipe tastes good or is well written.
- **Matching accuracy.** Fuzzy matching is tested on a small table. On the full table it can still pick a wrong food (for example "tomato purée" for "tomato"), which is listed as future work.
- **Evaluation with Gemini.** The offline suite was run with the mock only, so it shows that the metrics work, not how good the real model is.
- **The web page.** Its JavaScript is not unit tested. A test checks that the page calls the conversation, history and evaluation routes, and the full flow (adapt, adjust, history, evaluation) was checked once in a real browser with the mock. Layout and colors are not checked by tests.
- **Load, security and cross-browser tests** are out of scope for now.

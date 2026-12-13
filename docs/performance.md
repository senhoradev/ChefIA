# Latency and response time

## What was slow

Almost all of the waiting is the model. The code path (validation, domain guard, TACO search, ChromaDB context, macro maths, checks) takes about 45 to 90 ms. Before this work there were three problems:

1. **No timeout.** A Gemini call that hung kept the request waiting with no limit.
2. **No measurement.** There was no number for how long a request took, or which stage took it.
3. **The correction could double the wait.** A missed goal triggers a second model call, so a slow model meant twice the delay.

## What was done

| Change | Where | Effect |
|---|---|---|
| Request timeout on every Gemini call (text and voice), default 60 s | `GEMINI_TIMEOUT_SECONDS`, `GeminiLLMClient`, `GeminiTTSClient` | A hung call fails with a clear 502 instead of waiting forever. A timeout is not retried |
| Time per stage in every recipe | `timings` in the response: `total_ms`, `taco_ms`, `llm_ms`, `llm_calls`, `cache_hits`, `correction_skipped` | Shows where the time went. The web page shows it under each recipe |
| `Server-Timing` header on every response | `app/main.py` | The request time is visible in the browser DevTools, with no extra tool |
| Time budget for the correction, default 25 s | `CORRECTION_BUDGET_SECONDS` | If the first model answer already took longer than the budget, the second call is not made. The recipe comes back with a warning that says so |
| Cache of model answers, default 64 | `LLM_CACHE_SIZE` | An identical prompt is answered from memory. Retries, a page reload or the same demo run twice do not call the model again |
| Audio generated once per recipe | `RecipeEngine.generate_audio` | Clicking "listen" again reuses the WAV file instead of calling the voice model |
| Local models loaded when the server starts | `warm_up` in `app/main.py`, `WARM_UP_MODELS` | Without it, the first request waited about 9 s for the BERT model. Now it waits about 20 ms per search |
| NLI model loaded in float32 | `_default_pipeline` in `app/services/nli.py` | The model is published in float16, which is about 10 times slower on a CPU: 1.9 s per reason became 0.2 s, with the same answers |
| Domain guard answers cached | `DomainGuard` | Layer 2 (a model call) is asked once per text |

All settings live in `.env` (see `.env.example`). Setting the budget is a trade-off: the correction improves the result, and the budget only drops it when the wait would be too long.

## Measurements

From [`evidence/latency-report.txt`](evidence/latency-report.txt), 6 cases, server side times:

| Scenario | p50 | p95 | Model calls | Cache hits | Corrections skipped |
|---|---|---|---|---|---|
| A. Mock, first pass | 67 ms | 92 ms | 9 | 0 | 0 |
| A. Mock, second pass (same requests) | 58 ms | 79 ms | 0 | 9 | 0 |
| B. Simulated 800 ms model, first pass | 856 ms | 1673 ms | 9 | 0 | 0 |
| B. Simulated 800 ms model, second pass | 56 ms | 73 ms | 0 | 9 | 0 |
| C. Simulated 800 ms model, budget 0.5 s, no cache | 853 ms | 862 ms | 6 | 0 | 3 |

How to read it:

- **A:** with the mock, the request is the code path alone: the domain guard and the context search in ChromaDB (about 20 ms each) plus the TACO search and the checks. This is the floor. The cache does not help here because the guard and the search run on every request.
- **B:** 3 of the 6 cases miss the goal, so they need 2 model calls and take twice as long (p95 = 1.6 s). On the second pass every answer comes from the cache.
- **C:** with a tight budget, those 3 cases skip the correction. p95 drops from 1.6 s to 0.8 s, and the 3 recipes carry a warning.

Scenarios B and C add a fixed 800 ms wait per call (`--simulate-ms`) to show the mechanisms without spending Gemini quota. **They are not Gemini measurements.** With Gemini, run:

```powershell
$env:PYTHONUTF8 = "1"
.\.venv\Scripts\python.exe scripts\measure_latency.py --passes 2
```

## Limits

- The cache lives in memory. It is lost on restart and is not shared between server processes.
- Gemini answers are not deterministic. Serving a cached answer for an identical prompt is a choice: same request, same recipe.
- There is no streaming. The user waits for the whole answer. Streaming the steps would improve the perceived speed, but the macros can only be checked once the full ingredient list arrives.
- Real Gemini latency has not been measured with the script. One manual request with Gemini took 26.9 s for one model call, which skipped the correction (budget 25 s). With Gemini, layer 2 of the domain guard adds one more model call per new text.

# User acceptance tests

These scenarios describe what a user does and expects. Each one has an automated check in `tests/test_acceptance.py` (real TACO data, through HTTP, mock AI and voice) and a manual check to run in the interface before a real acceptance session. The use cases UC1 to UC3 come from [`proposal.md`](proposal.md).

Run the automated checks:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_acceptance.py -v
```

Result: 11 passed. Proof: [`evidence/acceptance-output.txt`](evidence/acceptance-output.txt).

## Scenarios

| ID | Given / When | Then (acceptance criteria) | Automated test |
|---|---|---|---|
| UA-01 (UC1) | I ask for a stroganoff with 45 g of protein per serving in the pressure cooker | The recipe is for the pressure cooker, the protein goal is met, nutrition comes from TACO, there are substitutions and at least 3 steps, and the disclaimer is shown | `test_ua01_...` |
| UA-02 (UC2) | I have chicken, onion and yogurt and ask for 40 g of protein in the air fryer | The recipe is for the air fryer, the goal is met, every ingredient is found in TACO and the steps give a temperature | `test_ua02_...` |
| UA-03 (UC3) | I ask to listen to the steps | I get a WAV file (24 kHz, mono) and the recipe keeps the audio link | `test_ua03_...` |
| UA-04 | I type an impossible goal, such as 500 g of protein | I get a 422 error that names the field, and no recipe is made | `test_ua04_...` |
| UA-05 | I send a request that is not about food (no ingredient exists in TACO) | I get a 422 error that says no food was found, and the AI is not called | `test_ua05_...` |
| UA-06 | I add an ingredient that is not in TACO | The request is refused (422) and the ingredient is named. `/foods/check` offers up to 2 TACO suggestions, and discarding the ingredient lets the recipe go on | `test_ua06_...` |
| UA-07 | I ask for "more protein" after a recipe | A new recipe has more protein, and the history shows both steps in order | `test_ua07_...` |
| UA-08 | I open the quality evaluation of a recipe | I see an overall score and one result per metric | `test_ua08_...` |
| UA-09 | I ask for a recipe that does not exist | I get 404 with "Receita não encontrada." | `test_ua09_...` |
| UA-10 | I read the cooking times of any recipe | They are inside the manual ranges, with no equipment warning | `test_ua10_...` (2 recipes) |

## Manual checklist (web interface)

Start the API and the interface as in the README, then check:

| ID | Steps | Expected |
|---|---|---|
| M-01 | Open `http://127.0.0.1:8000/` | The form appears with an example recipe and ingredients |
| M-02 | Click "Adaptar receita" | A recipe appears with the protein and calorie bars, the nutrition table, a warning if the goal is missed and the response time |
| M-03 | In "Conversa e avaliação", type "sem cebola" and click "Ajustar" | A new recipe appears without onion, with the same goal, and the history lists 2 steps |
| M-04 | Look at "Avaliação de qualidade" | An overall score and one line per metric, each with passou or falhou |
| M-05 | Click "Ouvir passo a passo" | An audio player appears and plays the steps |
| M-06 | Replace one ingredient with "notebook" and another with "frango recheado", then adapt | A "Conferir ingredientes" window opens. "frango recheado" offers up to 2 TACO suggestions plus "Descartar". "notebook" offers only "Descartar". "Continuar" stays disabled until each item is chosen, then the recipe is made |
| M-07 | Clear "Receita ou ideia" and click "Adaptar receita", then reload the page | A message asks for at least 3 letters and nothing is sent. After the reload, the fields keep what was typed |
| M-07 | Type a protein goal of 500 g and adapt | An error message names the field |
| M-08 | Open `/docs` | Swagger lists every endpoint, including refine, history and evaluation |

## Before a real acceptance session

- The automated checks use the mock. Run M-02 to M-05 once with `LLM_PROVIDER=gemini` to see real text and timing (it can take tens of seconds).
- Record who ran each check, the date and the result.
- Nutrition values are estimates, and the disclaimer must stay visible.

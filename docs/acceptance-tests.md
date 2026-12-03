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
| UA-06 | I add an ingredient that is not in TACO | It is listed as not found, with a warning, and gets no invented numbers | `test_ua06_...` |
| UA-07 | I ask for "more protein" after a recipe | A new recipe has more protein, and the history shows both steps in order | `test_ua07_...` |
| UA-08 | I open the quality evaluation of a recipe | I see an overall score and one result per metric | `test_ua08_...` |
| UA-09 | I ask for a recipe that does not exist | I get 404 with "Receita não encontrada." | `test_ua09_...` |
| UA-10 | I read the cooking times of any recipe | They are inside the manual ranges, with no equipment warning | `test_ua10_...` (2 recipes) |

## Manual checklist (Streamlit interface)

Start the API and the interface as in the README, then check:

| ID | Steps | Expected |
|---|---|---|
| M-01 | Open `http://localhost:8501` | The sidebar says "API online" and shows the active model and voice |
| M-02 | Type "Strogonoff de frango cremoso" in the chat | A recipe appears with protein, calories, fat and carbohydrates, a protein bar and a warning if the goal is missed |
| M-03 | Type "mais proteína" | A second recipe appears with more protein, and the sidebar history lists 2 steps |
| M-04 | Open the Avaliação tab | An overall score and a table of metrics, each with passed or failed |
| M-05 | Open the Áudio tab and click the button | An audio player appears and plays the steps |
| M-06 | Change the ingredients to something that is not food and start a new conversation | An error message appears in the chat, and no recipe is shown |
| M-07 | Stop the API and reload | The sidebar says the API could not be reached |
| M-08 | Click "Nova conversa" | The chat and the history are cleared |

## Before a real acceptance session

- The automated checks use the mock. Run M-02 to M-05 once with `LLM_PROVIDER=gemini` to see real text and timing (it can take tens of seconds).
- Record who ran each check, the date and the result.
- Nutrition values are estimates, and the disclaimer must stay visible.

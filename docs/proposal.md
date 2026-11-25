# ChefIA: project proposal

## Problem
Traditional recipes rarely meet a protein and calorie goal, and published cooking times are usually for
a stove or an oven. People who cook with an air fryer or an electric pressure cooker have to adapt the
recipe and the times by trial and error, and estimate the macros by hand.

## Goal
An API that receives a recipe, the available ingredients, the equipment and a goal per serving, and returns:
1. an adapted version, with justified substitutions;
2. a nutrition table calculated deterministically from TACO;
3. a step-by-step calibrated for the equipment;
4. the same step-by-step as audio, to listen to with busy hands.

## User and use cases
A person who trains or tracks their diet and cooks at home with an air fryer or an electric pressure cooker.
- **UC1:** "I want a stroganoff with 45 g of protein per serving in the pressure cooker."
- **UC2:** "I have chicken, onion and yogurt. What can I make in the air fryer with 40 g of protein?"
- **UC3:** "I want to listen to the step-by-step while I cook."

## Design decisions
- **Macros are deterministic.** The LLM receives the calculated numbers and never invents them; the system recalculates the final version.
- **Nutrition source:** TACO, as a local CSV (no request limits, and it has Brazilian foods).
- **Equipment:** a JSON table of time and temperature ranges; the prompt requires the model to respect the ranges.
- **Isolated providers:** `LLMClient` and `TTSClient` have mock and Gemini versions, chosen by an environment variable.

## Out of scope
User accounts, a database, image generation, conversation history and automatic evaluation of the model.

## Risks
Nutrition hallucination (mitigated by deterministic calculation), unsafe cooking times (ranges in a table),
extreme goals (limits validated in the schema) and dependence on API quota (mocks in tests and in development).

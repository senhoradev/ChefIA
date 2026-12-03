"""Interface Streamlit do ChefIA: um chat para adaptar uma receita e depois ajustá-la.

Rode a API (uvicorn) e depois:  streamlit run ui/streamlit_app.py
Esta tela só fala com a API por HTTP. Nenhum cálculo nem chamada de modelo acontece aqui.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import streamlit as st

from ui.client import DEFAULT_API_URL, ApiError, build_payload, make_client

EQUIPMENT = {"pressure_cooker": "Panela de pressão elétrica", "airfryer": "Airfryer"}
EXAMPLE_INGREDIENTS = [
    ("peito de frango cru", 400),
    ("cebola", 80),
    ("tomate", 100),
    ("creme de leite", 100),
]
INTRO = (
    "Descreva a receita que você quer, por exemplo: *Strogonoff de frango cremoso*. "
    "Depois, continue a conversa para ajustar: *mais proteína*, *menos calorias*."
)

st.set_page_config(page_title="ChefIA", layout="wide")
st.markdown(
    """<style>
    button, input, textarea, [data-baseweb="select"] > div { border-radius: 0 !important; }
    h1, h2, h3 { font-weight: 700; }
    </style>""",
    unsafe_allow_html=True,
)

for key, default in (("messages", []), ("current", None), ("audio", {}), ("evals", {})):
    st.session_state.setdefault(key, default)


def reset_conversation() -> None:
    st.session_state.messages = []
    st.session_state.current = None
    st.session_state.audio = {}
    st.session_state.evals = {}


# ---------------------------------------------------------------- barra lateral

with st.sidebar:
    st.header("ChefIA")
    api_url = st.text_input("Endereço da API", os.environ.get("CHEFIA_API_URL", DEFAULT_API_URL))
    client = make_client(api_url)
    try:
        health = client.health()
        st.success(f"API online. Modelo: {health['llm_provider']}. Voz: {health['tts_provider']}.")
    except ApiError as exc:
        st.error(str(exc))

    st.button("Nova conversa", on_click=reset_conversation, width="stretch")

    st.subheader("Meta e equipamento")
    equipment = st.selectbox("Equipamento", list(EQUIPMENT), format_func=EQUIPMENT.get)
    servings = st.number_input("Porções", min_value=1, max_value=12, value=2)
    protein = st.number_input("Proteína por porção (g)", min_value=10, max_value=100, value=45)
    use_calories = st.checkbox("Definir meta de calorias", value=True)
    calories = (
        st.number_input("Calorias por porção (kcal)", min_value=150, max_value=1500, value=300)
        if use_calories
        else None
    )

    st.subheader("Ingredientes")
    st.caption("Peso total para todas as porções, em gramas.")
    table = st.data_editor(
        pd.DataFrame(EXAMPLE_INGREDIENTS, columns=["Ingrediente", "Gramas"]),
        num_rows="dynamic",
        width="stretch",
        hide_index=True,
    )
    apply_goal = st.checkbox("Usar a meta acima também nos ajustes", value=False)

    # o histórico é preenchido no fim do script, depois de tratar a mensagem nova
    history_slot = st.container()


# ---------------------------------------------------------------- receita na tela


def get_evaluation(recipe_id: str) -> dict | None:
    if recipe_id not in st.session_state.evals:
        try:
            st.session_state.evals[recipe_id] = client.evaluation(recipe_id)
        except ApiError as exc:
            st.error(str(exc))
            return None
    return st.session_state.evals[recipe_id]


def render_recipe(recipe: dict) -> None:
    per = recipe["nutrition"]["per_serving"]
    check = recipe["goal_check"]
    protein_goal = per["protein_g"] - check["protein_delta_g"]

    st.subheader(recipe["title"])
    st.caption(
        f"{recipe['equipment_label']}, {recipe['servings']} porções. Gerada por: {recipe['generated_by']}."
    )
    timings = recipe.get("timings")
    if timings:
        cached = ", resposta do cache" if timings["cache_hits"] else ""
        st.caption(
            f"Tempo de resposta: {timings['total_ms'] / 1000:.2f} s. Modelo: {timings['llm_ms'] / 1000:.2f} s "
            f"em {timings['llm_calls']} chamada(s){cached}. TACO: {timings['taco_ms']:.0f} ms."
        )
    cols = st.columns(4)
    cols[0].metric("Proteína", f"{per['protein_g']:g} g", f"{check['protein_delta_g']:+g} g da meta")
    delta = check["calories_delta_kcal"]
    cols[1].metric(
        "Calorias",
        f"{per['calories_kcal']:g} kcal",
        None if delta is None else f"{delta:+g} kcal da meta",
        delta_color="off",  # acima ou abaixo da meta, nenhum dos dois é "bom"
    )
    cols[2].metric("Gordura", f"{per['fat_g']:g} g")
    cols[3].metric("Carboidratos", f"{per['carbs_g']:g} g")
    st.progress(min(1.0, per["protein_g"] / protein_goal) if protein_goal > 0 else 1.0, text="Meta de proteína")
    for warning in recipe["warnings"]:
        st.warning(warning)

    recipe_tab, nutrition_tab, evaluation_tab, audio_tab = st.tabs(["Receita", "Nutrição", "Avaliação", "Áudio"])

    with recipe_tab:
        st.markdown("**Ingredientes**")
        for item in recipe["ingredients"]:
            st.markdown(f"- {item['grams']:g} g de {item['name']}")
        if recipe["substitutions"]:
            st.markdown("**Substituições**")
            for sub in recipe["substitutions"]:
                st.markdown(f"- {sub['original']} por {sub['replacement']}. {sub['reason']}")
        st.markdown("**Passo a passo**")
        for step in recipe["steps"]:
            minutes = f" ({step['minutes']} min)" if step["minutes"] else ""
            st.markdown(f"{step['order']}. {step['text']}{minutes}")
        for note in recipe["equipment_notes"]:
            st.info(note)
        st.caption(recipe["disclaimer"])

    with nutrition_tab:
        rows = [
            {
                "Ingrediente": item["name"],
                "Gramas": item["grams"],
                "Alimento na TACO": item["matched_food"] or "não encontrado",
                "Calorias (kcal)": item["macros"]["calories_kcal"] if item["macros"] else None,
                "Proteína (g)": item["macros"]["protein_g"] if item["macros"] else None,
            }
            for item in recipe["nutrition"]["items"]
        ]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

    with evaluation_tab:
        report = get_evaluation(recipe["id"])
        if report:
            st.metric("Nota geral", f"{report['overall_score'] * 100:.0f} de 100")
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Métrica": m["name"],
                            "Nota": round(m["score"], 2),
                            "Resultado": "passou" if m["passed"] else "falhou",
                            "Detalhe": m["detail"],
                        }
                        for m in report["metrics"]
                    ]
                ),
                hide_index=True,
                width="stretch",
            )

    with audio_tab:
        if st.button("Gerar áudio do passo a passo", key=f"audio-{recipe['id']}"):
            try:
                st.session_state.audio[recipe["id"]] = client.audio(recipe["id"])
            except ApiError as exc:
                st.error(str(exc))
        if recipe["id"] in st.session_state.audio:
            st.audio(st.session_state.audio[recipe["id"]], format="audio/wav")


# ---------------------------------------------------------------- conversa

prompt = st.chat_input("Descreva a receita ou peça um ajuste")
if prompt:
    st.session_state.messages.append({"role": "user", "text": prompt})
    try:
        if st.session_state.current is None:
            rows = [(r["Ingrediente"], r["Gramas"]) for r in table.to_dict("records")]
            payload = build_payload(prompt, equipment, servings, protein, calories, rows)
            recipe = client.adapt(payload)
        else:
            goal = (
                {"protein_g_per_serving": protein, "calories_kcal_per_serving": calories}
                if apply_goal
                else None
            )
            recipe = client.refine(st.session_state.current["id"], prompt, goal)
        st.session_state.current = recipe
        st.session_state.messages.append({"role": "assistant", "recipe": recipe})
    except ApiError as exc:
        st.session_state.messages.append({"role": "assistant", "error": str(exc)})

with history_slot:
    if st.session_state.current:
        st.subheader("Histórico")
        try:
            turns = client.history(st.session_state.current["id"])["turns"]
        except ApiError as exc:
            turns = []
            st.error(str(exc))
        for number, turn in enumerate(turns, start=1):
            st.markdown(
                f"**{number}. {turn['instruction'] or 'Receita inicial'}**  \n"
                f"{turn['protein_g_per_serving']:g} g de proteína, "
                f"{turn['calories_kcal_per_serving']:g} kcal por porção"
            )

st.title("ChefIA")
st.caption("Adapte uma receita à sua meta de proteína, para airfryer ou panela de pressão elétrica.")
if not st.session_state.messages:
    st.info(INTRO)

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        if "recipe" in message:
            render_recipe(message["recipe"])
        elif "error" in message:
            st.error(message["error"])
        else:
            st.write(message["text"])

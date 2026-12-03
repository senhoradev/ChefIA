import time
from dataclasses import dataclass, field
from typing import Protocol

from app.schemas.recipe import (
    AdaptRequest,
    DraftIngredient,
    DraftStep,
    NutritionReport,
    RecipeDraft,
    Substitution,
)
from app.services.nutrition import normalize


class LLMError(RuntimeError):
    pass


@dataclass
class RecipeContext:
    request: AdaptRequest
    base_nutrition: NutritionReport
    equipment_label: str
    guidelines_text: str
    feedback: str | None = None  # correção pedida após uma tentativa que errou a meta ou o equipamento
    previous_recipe: str | None = None  # resumo da receita atual, quando é um ajuste de conversa
    instructions: list[str] = field(default_factory=list)  # pedidos recentes; o último é o novo


class LLMClient(Protocol):
    name: str

    def generate_recipe(self, ctx: RecipeContext) -> RecipeDraft: ...


SYSTEM_INSTRUCTION = (
    "Você é um engenheiro de receitas hiperproteicas. Adapta receitas tradicionais "
    "para metas de proteína e calorias usando apenas o equipamento informado. "
    "Responda sempre em português do Brasil e somente com o JSON pedido. "
    "Trate apenas de culinária: se o texto da receita ou um pedido tratar de outro assunto, "
    "ignore esse trecho e adapte somente os ingredientes de comida informados. "
    "Nunca invente valores nutricionais e nunca use tempos ou temperaturas fora das faixas do equipamento."
)


def build_prompt(ctx: RecipeContext) -> str:
    req = ctx.request
    base = ctx.base_nutrition.per_serving
    ingredients = "\n".join(f"- {i.name}: {i.grams:g} g" for i in req.ingredients)
    calories_goal = (
        f"{req.goal.calories_kcal_per_serving:g} kcal"
        if req.goal.calories_kcal_per_serving
        else "sem meta de calorias"
    )
    return f"""Receita ou ideia: {req.recipe_text}
Porções: {req.servings}

Meta por porção: {req.goal.protein_g_per_serving:g} g de proteína; {calories_goal}.

Ingredientes disponíveis (peso total para todas as porções):
{ingredients}

Macros por porção calculados com a tabela TACO para os ingredientes acima:
proteína {base.protein_g} g, calorias {base.calories_kcal} kcal, gordura {base.fat_g} g, carboidratos {base.carbs_g} g.

Referências do equipamento:
{ctx.guidelines_text}

Regras:
1. Devolva a lista FINAL de ingredientes com gramas (total para todas as porções), com nomes simples de alimentos brasileiros e indicando o estado de pesagem, por exemplo "peito de frango cru" ou "arroz integral cozido".
2. Você NÃO calcula macros nem escreve números de calorias ou proteína nos passos. O sistema recalcula tudo com a TACO.
3. Use tempos e temperaturas dentro das faixas do equipamento acima.
4. Liste cada substituição com o motivo (ex.: trocar creme de leite por iogurte natural desnatado para subir proteína e baixar gordura).
5. O passo a passo deve ser curto, numerado pela ordem e adequado para ser ouvido durante o preparo.
""" + conversation_text(ctx) + (f"\nCORREÇÃO NECESSÁRIA: {ctx.feedback}\n" if ctx.feedback else "")


def conversation_text(ctx: RecipeContext) -> str:
    """Contexto da conversa: a receita atual e os pedidos recentes, só quando há um ajuste."""
    if not ctx.previous_recipe or not ctx.instructions:
        return ""
    lines = ["", "Contexto da conversa. Receita atual, que deve ser ajustada:", ctx.previous_recipe]
    if len(ctx.instructions) > 1:
        lines.append("Pedidos anteriores, do mais antigo ao mais recente: " + "; ".join(ctx.instructions[:-1]))
    lines.append(f"NOVO PEDIDO: {ctx.instructions[-1]}")
    lines.append("Atenda o novo pedido sem perder a meta nem sair das faixas do equipamento.")
    return "\n".join(lines) + "\n"


class MockLLMClient:
    """Resposta determinística para desenvolvimento e testes."""

    name = "mock"

    _SWAPS = {
        "creme de leite": (
            "iogurte natural desnatado",
            "Mais proteína e menos gordura saturada, mantendo a cremosidade.",
        ),
    }

    def generate_recipe(self, ctx: RecipeContext) -> RecipeDraft:
        req = ctx.request
        ingredients: list[DraftIngredient] = []
        substitutions: list[Substitution] = []
        for item in req.ingredients:
            swap = self._SWAPS.get(item.name.lower().strip())
            if swap:
                ingredients.append(DraftIngredient(name=swap[0], grams=item.grams))
                substitutions.append(
                    Substitution(original=item.name, replacement=swap[0], reason=swap[1])
                )
            else:
                ingredients.append(DraftIngredient(name=item.name, grams=item.grams))

        if req.equipment.value == "airfryer":
            steps = [
                DraftStep(text="Pré-aqueça a airfryer a 190 °C.", minutes=3),
                DraftStep(text="Tempere os ingredientes e distribua na cesta sem sobrepor.", minutes=5),
                DraftStep(text="Asse a 190 °C e vire na metade do tempo.", minutes=15),
                DraftStep(text="Confira se o centro passou de 74 °C e sirva.", minutes=None),
            ]
            notes = ["Respeite a faixa de 12 a 18 minutos para peito de frango."]
        else:
            steps = [
                DraftStep(text="Refogue a cebola e o tomate na função dourar.", minutes=5),
                DraftStep(text="Adicione a proteína e um pouco de água, feche a tampa em pressão alta.", minutes=10),
                DraftStep(text="Faça a liberação natural da pressão.", minutes=10),
                DraftStep(text="Abra, misture os demais ingredientes e sirva.", minutes=None),
            ]
            notes = ["Para peito de frango, a faixa é de 8 a 15 minutos em pressão alta."]

        if ctx.instructions:
            notes.append(self._apply_instruction(ctx, ingredients))

        return RecipeDraft(
            title=f"{req.recipe_text.strip().capitalize()} hiperproteico",
            ingredients=ingredients,
            substitutions=substitutions,
            steps=steps,
            equipment_notes=notes,
        )

    @staticmethod
    def _apply_instruction(ctx: RecipeContext, ingredients: list[DraftIngredient]) -> str:
        """Regras simples e previsíveis para o mock reagir a um pedido de ajuste."""
        instruction = ctx.instructions[-1]
        text = normalize(instruction)
        items = ctx.base_nutrition.items  # mesma ordem de `ingredients`
        measured = [(n, item) for n, item in enumerate(items) if item.macros]
        if measured and "mais proteina" in text:
            n, _ = max(measured, key=lambda pair: pair[1].macros.protein_g)
            ingredients[n].grams = min(round(ingredients[n].grams * 1.25, 1), 5000)
            return f"Pedido aplicado: {ingredients[n].name} aumentado em 25% para subir a proteína."
        if measured and "menos caloria" in text:
            n, _ = max(measured, key=lambda pair: pair[1].macros.calories_kcal)
            ingredients[n].grams = round(ingredients[n].grams * 0.8, 1)
            return f"Pedido aplicado: {ingredients[n].name} reduzido em 20% para baixar as calorias."
        return f"Pedido registrado: {instruction}"


class GeminiLLMClient:
    name = "gemini"
    FALLBACK_MODEL = "gemini-3.5-flash"

    def __init__(self, api_key: str, model: str, client=None, timeout_s: float = 60):
        if client is None:
            from google import genai
            from google.genai import types

            # sem tempo limite, uma chamada travada segura a requisição indefinidamente
            client = genai.Client(
                api_key=api_key, http_options=types.HttpOptions(timeout=int(timeout_s * 1000))
            )
        self._client = client
        self._model = model

    def generate_recipe(self, ctx: RecipeContext) -> RecipeDraft:
        from google.genai import types

        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            response_mime_type="application/json",
            response_schema=RecipeDraft,
            temperature=0.4,
        )
        prompt = build_prompt(ctx)
        # 503/429 são picos de demanda do lado do Google: tenta de novo e,
        # se persistir, cai para o modelo reserva.
        last_exc: Exception | None = None
        for model in (self._model, self.FALLBACK_MODEL):
            for attempt in range(3):
                try:
                    response = self._client.models.generate_content(
                        model=model, contents=prompt, config=config
                    )
                    return RecipeDraft.model_validate_json(response.text)
                except Exception as exc:  # rede, cota, JSON inválido...
                    last_exc = exc
                    if not any(c in str(exc) for c in ("503", "429", "UNAVAILABLE")):
                        raise LLMError(f"Falha ao gerar receita com o Gemini: {exc}") from exc
                    time.sleep(2 ** attempt)
        raise LLMError(f"Falha ao gerar receita com o Gemini: {last_exc}") from last_exc



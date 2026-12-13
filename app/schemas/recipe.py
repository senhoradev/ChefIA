from enum import Enum

from pydantic import BaseModel, Field


class Equipment(str, Enum):
    airfryer = "airfryer"
    pressure_cooker = "pressure_cooker"


# ---------- Entrada ----------


class IngredientIn(BaseModel):
    name: str = Field(min_length=2, max_length=80, examples=["peito de frango cru"])
    grams: float = Field(gt=0, le=5000, examples=[400])


class Goal(BaseModel):
    protein_g_per_serving: float = Field(
        ge=10, le=100, description="Meta de proteína por porção, em gramas."
    )
    calories_kcal_per_serving: float | None = Field(
        default=None,
        ge=150,
        le=1500,
        description="Meta opcional de calorias por porção (aceita variação de 10%).",
    )


class AdaptRequest(BaseModel):
    recipe_text: str = Field(
        min_length=3,
        max_length=2000,
        description="Receita tradicional ou ideia de prato a ser adaptada.",
    )
    equipment: Equipment
    servings: int = Field(default=1, ge=1, le=12)
    goal: Goal
    ingredients: list[IngredientIn] = Field(
        min_length=1,
        max_length=30,
        description="Ingredientes disponíveis, com o peso total para todas as porções.",
    )

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "recipe_text": "Strogonoff de frango cremoso",
                    "equipment": "pressure_cooker",
                    "servings": 2,
                    "goal": {"protein_g_per_serving": 45, "calories_kcal_per_serving": 300},
                    "ingredients": [
                        {"name": "peito de frango cru", "grams": 400},
                        {"name": "cebola", "grams": 80},
                        {"name": "tomate", "grams": 100},
                        {"name": "creme de leite", "grams": 100},
                    ],
                }
            ]
        }
    }


# ---------- Rascunho do LLM (sem restrições, para o response_schema do Gemini) ----------


class DraftIngredient(BaseModel):
    name: str
    grams: float


class DraftStep(BaseModel):
    text: str
    minutes: int | None = None


class Substitution(BaseModel):
    original: str
    replacement: str
    reason: str


class RecipeDraft(BaseModel):
    title: str
    ingredients: list[DraftIngredient]
    substitutions: list[Substitution]
    steps: list[DraftStep]
    equipment_notes: list[str]


# ---------- Nutrição ----------


class Macros(BaseModel):
    calories_kcal: float
    protein_g: float
    fat_g: float
    carbs_g: float
    fiber_g: float


class IngredientNutrition(BaseModel):
    name: str
    grams: float
    matched_food: str | None = None
    food_id: int | None = None
    macros: Macros | None = None


class NutritionReport(BaseModel):
    source: str = "TACO (Unicamp)"
    total: Macros
    per_serving: Macros
    items: list[IngredientNutrition]
    unmatched: list[str]


class GoalCheck(BaseModel):
    protein_ok: bool
    protein_delta_g: float
    calories_ok: bool | None = None
    calories_delta_kcal: float | None = None


# ---------- Saída ----------


class RecipeStep(BaseModel):
    order: int
    text: str
    minutes: int | None = None


class Timings(BaseModel):
    total_ms: float = Field(description="Tempo total da geração no servidor.")
    taco_ms: float = Field(description="Busca e cálculo na TACO, somando todas as tentativas.")
    llm_ms: float = Field(description="Tempo esperando o modelo, somando todas as chamadas.")
    llm_calls: int = Field(description="Chamadas feitas ao modelo (1, ou 2 com correção).")
    cache_hits: int = Field(description="Respostas do modelo reaproveitadas do cache.")
    correction_skipped: bool = Field(
        default=False, description="A correção não foi pedida porque a 1ª resposta demorou demais."
    )
    guard_ms: float = Field(default=0.0, description="Guarda de domínio: camada BERT e camada Gemini.")
    knowledge_ms: float = Field(default=0.0, description="Busca do contexto na base (ChromaDB).")


class RecipeResponse(BaseModel):
    id: str
    title: str
    equipment: Equipment
    equipment_label: str
    servings: int
    ingredients: list[DraftIngredient]
    substitutions: list[Substitution]
    steps: list[RecipeStep]
    equipment_notes: list[str]
    nutrition: NutritionReport
    goal_check: GoalCheck
    warnings: list[str]
    disclaimer: str
    generated_by: str
    audio_url: str | None = None
    parent_id: str | None = None
    instruction: str | None = None
    timings: Timings | None = None
    context: list[str] = Field(
        default_factory=list, description="Alimentos da TACO achados no ChromaDB e enviados ao modelo."
    )


class AudioResponse(BaseModel):
    recipe_id: str
    audio_url: str
    format: str = "wav"
    script_chars: int


# ---------- Catálogos ----------


class FoodOut(BaseModel):
    id: int
    name: str
    category: str
    per_100g: Macros
    score: float


class CookingGuideline(BaseModel):
    category: str
    food: str
    temperature_c: list[int] | None = None
    pressure: str | None = None
    minutes: list[int]
    tips: str


class EquipmentOut(BaseModel):
    id: Equipment
    label: str
    notes: list[str]
    guidelines: list[CookingGuideline]


# ---------- Conferência dos ingredientes na TACO ----------


class FoodSuggestion(BaseModel):
    id: int
    name: str
    score: float


class IngredientCheck(BaseModel):
    name: str
    grams: float
    found: bool
    food: FoodSuggestion | None = None
    suggestions: list[FoodSuggestion] = []


class IngredientsCheckRequest(BaseModel):
    ingredients: list[IngredientIn] = Field(min_length=1, max_length=30)


class IngredientsCheckResponse(BaseModel):
    all_found: bool
    items: list[IngredientCheck]


# ---------- Conversa ----------


class RefineRequest(BaseModel):
    instruction: str = Field(
        min_length=3,
        max_length=500,
        description="Pedido de ajuste sobre a receita atual, em texto livre.",
        examples=["mais proteína e menos calorias"],
    )
    goal: Goal | None = Field(
        default=None, description="Nova meta opcional. Sem ela, vale a meta anterior."
    )


class ConversationTurn(BaseModel):
    recipe_id: str
    parent_id: str | None
    instruction: str | None
    title: str
    protein_g_per_serving: float
    calories_kcal_per_serving: float


class ConversationHistory(BaseModel):
    recipe_id: str
    turns: list[ConversationTurn]


# ---------- Avaliação ----------


class MetricResult(BaseModel):
    name: str
    score: float = Field(ge=0, le=1)
    passed: bool
    detail: str


class EvaluationReport(BaseModel):
    recipe_id: str
    overall_score: float = Field(ge=0, le=1)
    passed: bool
    metrics: list[MetricResult]

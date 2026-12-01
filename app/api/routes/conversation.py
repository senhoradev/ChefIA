from fastapi import APIRouter, Depends, HTTPException

from app.dependencies import get_engine
from app.schemas.recipe import (
    ConversationHistory,
    EvaluationReport,
    RecipeResponse,
    RefineRequest,
)
from app.services.llm import LLMError
from app.services.recipe_engine import RecipeEngine, RecipeNotFound

router = APIRouter(prefix="/recipes")

NOT_FOUND = "Receita não encontrada."


@router.post(
    "/{recipe_id}/refine",
    tags=["Conversa"],
    response_model=RecipeResponse,
    summary="Ajustar uma receita com um novo pedido",
    description=(
        "Continua a conversa: o pedido novo e os últimos pedidos entram no prompt junto com a receita "
        "atual. A nutrição é recalculada e a meta conferida de novo."
    ),
)
def refine_recipe(
    recipe_id: str, body: RefineRequest, engine: RecipeEngine = Depends(get_engine)
):
    try:
        return engine.refine(recipe_id, body.instruction, body.goal)
    except RecipeNotFound:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get(
    "/{recipe_id}/history",
    tags=["Conversa"],
    response_model=ConversationHistory,
    summary="Histórico de ajustes até esta receita",
)
def recipe_history(recipe_id: str, engine: RecipeEngine = Depends(get_engine)):
    try:
        return engine.history(recipe_id)
    except RecipeNotFound:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None


@router.get(
    "/{recipe_id}/evaluation",
    tags=["Avaliação"],
    response_model=EvaluationReport,
    summary="Métricas de qualidade da receita",
    description=(
        "Calculadas pelo código, sem chamar o modelo: meta de proteína e calorias, cobertura da TACO, "
        "faixas do equipamento e estrutura da receita."
    ),
)
def recipe_evaluation(recipe_id: str, engine: RecipeEngine = Depends(get_engine)):
    try:
        return engine.evaluate(recipe_id)
    except RecipeNotFound:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None

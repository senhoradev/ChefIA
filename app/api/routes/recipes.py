from fastapi import APIRouter, Depends, HTTPException

from app.dependencies import get_engine
from app.schemas.recipe import AdaptRequest, AudioResponse, RecipeResponse
from app.services.llm import LLMError
from app.services.recipe_engine import RecipeEngine, RecipeNotFound
from app.services.tts import TTSError

router = APIRouter(prefix="/recipes", tags=["Receitas"])


@router.post(
    "/adapt",
    response_model=RecipeResponse,
    summary="Adaptar receita para uma meta de proteína",
    description=(
        "Calcula os macros dos ingredientes com a TACO, pede ao modelo uma versão adaptada "
        "ao equipamento e recalcula a nutrição da versão final."
    ),
)
def adapt_recipe(req: AdaptRequest, engine: RecipeEngine = Depends(get_engine)):
    try:
        return engine.adapt(req)
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/{recipe_id}", response_model=RecipeResponse, summary="Consultar receita gerada")
def get_recipe(recipe_id: str, engine: RecipeEngine = Depends(get_engine)):
    try:
        return engine.get(recipe_id)
    except RecipeNotFound:
        raise HTTPException(status_code=404, detail="Receita não encontrada.") from None


@router.post(
    "/{recipe_id}/audio",
    response_model=AudioResponse,
    summary="Gerar o passo a passo em áudio (modo mãos livres)",
)
def generate_audio(recipe_id: str, engine: RecipeEngine = Depends(get_engine)):
    try:
        return engine.generate_audio(recipe_id)
    except RecipeNotFound:
        raise HTTPException(status_code=404, detail="Receita não encontrada.") from None
    except TTSError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

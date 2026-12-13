from fastapi import APIRouter, Depends, Query

from app.dependencies import get_engine
from app.schemas.recipe import (
    EquipmentOut,
    FoodOut,
    IngredientsCheckRequest,
    IngredientsCheckResponse,
)
from app.services.recipe_engine import RecipeEngine

router = APIRouter()


@router.get("/foods/search", response_model=list[FoodOut], tags=["Alimentos"],
            summary="Buscar alimentos na TACO")
def search_foods(
    q: str = Query(min_length=2, examples=["frango"]),
    limit: int = Query(default=5, ge=1, le=20),
    engine: RecipeEngine = Depends(get_engine),
):
    return [
        FoodOut(id=f.id, name=f.name, category=f.category, per_100g=f.per_100g(), score=score)
        for f, score in engine.foods.search(q, limit)
    ]


@router.post(
    "/foods/check",
    response_model=IngredientsCheckResponse,
    tags=["Alimentos"],
    summary="Conferir os ingredientes na TACO",
    description=(
        "Diz, para cada ingrediente, qual alimento da TACO foi achado. Quando não existe, devolve até "
        "2 sugestões da tabela. O cliente escolhe uma sugestão ou descarta o ingrediente: "
        "/recipes/adapt recusa qualquer ingrediente que não esteja na TACO."
    ),
)
def check_ingredients(body: IngredientsCheckRequest, engine: RecipeEngine = Depends(get_engine)):
    items = engine.check_ingredients(body.ingredients)
    return IngredientsCheckResponse(all_found=all(i.found for i in items), items=items)


@router.get("/equipment", response_model=list[EquipmentOut], tags=["Equipamentos"],
            summary="Equipamentos e faixas de cocção de referência")
def list_equipment(engine: RecipeEngine = Depends(get_engine)):
    return engine.equipment.list_all()

from fastapi import APIRouter, Depends, Query

from app.dependencies import get_engine
from app.schemas.recipe import EquipmentOut, FoodOut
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


@router.get("/equipment", response_model=list[EquipmentOut], tags=["Equipamentos"],
            summary="Equipamentos e faixas de cocção de referência")
def list_equipment(engine: RecipeEngine = Depends(get_engine)):
    return engine.equipment.list_all()

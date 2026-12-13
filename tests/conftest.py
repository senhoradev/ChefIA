import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.dependencies import get_engine
from app.main import app
from app.services.equipment import EquipmentCatalog
from app.services.llm import MockLLMClient
from app.services.nutrition import Food, FoodTable
from app.services.recipe_engine import RecipeEngine
from app.services.tts import MockTTSClient
from app.config import BASE_DIR


@pytest.fixture
def foods() -> FoodTable:
    """Tabela mínima com valores redondos, para cálculos fáceis de conferir."""
    return FoodTable(
        [
            Food(1, "Frango, peito, sem pele, cru", "Carnes", 120, 20, 4, 0, 0),
            Food(2, "Frango, peito, sem pele, grelhado", "Carnes", 160, 30, 3, 0, 0),
            Food(3, "Iogurte, natural, desnatado", "Leite", 40, 4, 0, 6, 0),
            Food(4, "Cebola, crua", "Hortaliças", 40, 2, 0, 9, 2),
            Food(5, "Creme de Leite", "Leite", 221, 1.5, 22.5, 4.5, 0),
        ]
    )


@pytest.fixture
def equipment() -> EquipmentCatalog:
    return EquipmentCatalog.from_json(BASE_DIR / "data" / "equipment_profiles.json")


@pytest.fixture
def engine(foods, equipment, tmp_path) -> RecipeEngine:
    return RecipeEngine(foods, equipment, MockLLMClient(), MockTTSClient(), tmp_path / "audio")


@pytest.fixture
def client(engine):
    app.dependency_overrides[get_engine] = lambda: engine
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture(scope="module")
def settings() -> Settings:
    return get_settings()


@pytest.fixture
def real_engine(settings, tmp_path) -> RecipeEngine:
    """Engine with the real TACO table and equipment profiles, but mock LLM and TTS."""
    return RecipeEngine(
        FoodTable.from_csv(settings.taco_path),
        EquipmentCatalog.from_json(settings.equipment_path),
        MockLLMClient(),
        MockTTSClient(),
        tmp_path / "audio",
    )


@pytest.fixture
def real_client(real_engine):
    app.dependency_overrides[get_engine] = lambda: real_engine
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def adapt_payload() -> dict:
    return {
        "recipe_text": "Strogonoff de frango",
        "equipment": "pressure_cooker",
        "servings": 2,
        "goal": {"protein_g_per_serving": 40, "calories_kcal_per_serving": 300},
        "ingredients": [
            {"name": "peito de frango cru", "grams": 400},
            {"name": "cebola", "grams": 100},
            {"name": "creme de leite", "grams": 100},
        ],
    }

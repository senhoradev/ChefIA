"""Base de conhecimento: a TACO no ChromaDB (real), com um embedding falso de palavras."""
import chromadb.utils.embedding_functions as chroma_functions
import pytest

from app.services.knowledge import (
    ChromaKnowledgeBase,
    comparison_text,
    food_document,
    sentence_embedding,
)
from app.services.llm import MockLLMClient
from app.services.nutrition import Food, FoodTable
from app.services.recipe_engine import RecipeEngine
from app.services.tts import MockTTSClient
from tests.fakes import FakeKnowledge, FakeNLI, WordEmbedding, near

CREAM = Food(5, "Creme de Leite", "Leite", 221, 1.5, 22.5, 4.5, 0)
YOGURT = Food(3, "Iogurte, natural, desnatado", "Leite", 41, 3.8, 0.3, 5.8, 0)


@pytest.fixture
def guarded_engine(foods, equipment, tmp_path):
    return RecipeEngine(
        foods, equipment, MockLLMClient(), MockTTSClient(), tmp_path / "audio",
        knowledge=FakeKnowledge([near("Frango", 0.2)]), nli=FakeNLI(),
    )


def _base(foods, path=None, model="fake", calls=None):
    def factory():
        if calls is not None:
            calls.append(model)
        return WordEmbedding()

    return ChromaKnowledgeBase(foods.all(), factory, model, path)


def test_food_document_has_name_category_and_values_per_100g():
    text = food_document(CREAM)
    assert text.startswith("Creme de Leite. Categoria: Leite.")
    assert "221 kcal" in text and "22.5 g de gordura" in text and "1.5 g de proteína" in text


def test_comparison_text_turns_numbers_into_sentences():
    text = comparison_text(CREAM, YOGURT)
    assert "Iogurte natural desnatado tem menos gordura que creme de leite (0.3 g contra 22.5 g" in text
    assert "tem mais proteína que" in text
    assert "tem quantidade parecida de fibra que" in text


def test_search_finds_the_food_with_words_in_common(foods):
    base = _base(foods)
    hits = base.search("iogurte desnatado", k=2)
    assert hits[0].name == "Iogurte, natural, desnatado"
    assert hits[0].distance < hits[1].distance
    assert hits[0].text == food_document(foods.match("iogurte natural desnatado"))


def test_search_never_asks_for_more_than_the_table_has(foods):
    assert len(_base(foods).search("frango", k=50)) == len(foods)


def test_empty_text_returns_nothing_and_loads_nothing(foods):
    calls = []
    base = _base(foods, calls=calls)
    assert base.search("   ") == []
    assert calls == []  # o modelo só é carregado na primeira busca de verdade


def test_document_by_id(foods):
    base = _base(foods)
    assert base.document(4).startswith("Cebola, crua.")
    assert base.document(999) is None


def test_persistent_base_is_built_once_and_rebuilt_for_another_model(foods, tmp_path):
    _base(foods, tmp_path).search("cebola")
    again = _base(foods, tmp_path)
    again.search("cebola")
    assert again._collection.count() == len(foods)

    other = _base(foods, tmp_path, model="outro")
    other.search("cebola")
    assert other._collection.metadata["model"] == "outro"
    assert other._collection.count() == len(foods)


def test_persistent_base_is_rebuilt_when_a_food_changes(foods, tmp_path):
    _base(foods, tmp_path).search("cebola")
    changed = FoodTable([*foods.all()[:-1], Food(5, "Creme de Leite", "Laticínios", 221, 1.5, 22.5, 4.5, 0)])
    base = _base(changed, tmp_path)
    assert "Categoria: Laticínios" in base.search("creme de leite", k=1)[0].text


def test_sentence_embedding_uses_the_given_model(monkeypatch):
    class Dummy:
        def __init__(self, model_name):
            self.model_name = model_name

    monkeypatch.setattr(chroma_functions, "SentenceTransformerEmbeddingFunction", Dummy)
    assert sentence_embedding("modelo-x").model_name == "modelo-x"


@pytest.mark.parametrize("text", ["cebola", "frango cru"])
def test_distances_are_between_zero_and_two(foods, text):
    assert all(0 <= hit.distance <= 2 for hit in _base(foods).search(text, k=5))


def test_csv_page_header_category_continues_the_previous_one(settings):
    table = FoodTable.from_csv(settings.taco_path)
    by_id = {f.id: f for f in table.all()}
    assert not any(f.category.startswith("Número do") for f in table.all())
    assert by_id[32].category == "Cereais e derivados"  # farinha de centeio, depois da quebra de página
    assert by_id[279].category == "Pescados e frutos do mar"  # bacalhau


def test_warm_up_loads_the_local_models(guarded_engine):
    guarded_engine.warm_up()
    assert guarded_engine.knowledge.queries == ["frango"] and len(guarded_engine.nli.calls) == 1


def test_warm_up_without_models_does_nothing(engine):
    engine.warm_up()


def test_server_start_warms_up_only_when_configured(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    from app.config import Settings

    started = []
    monkeypatch.setattr(main, "warm_up", lambda: started.append(True))
    for flag in (False, True):
        monkeypatch.setattr(main, "get_settings", lambda flag=flag: Settings(_env_file=None, warm_up_models=flag))
        with TestClient(main.app):
            pass
    import time

    for _ in range(50):
        if started:
            break
        time.sleep(0.01)
    assert started == [True]


def test_warm_up_function_uses_the_engine(monkeypatch):
    from app import main

    calls = []
    monkeypatch.setattr(main, "get_engine", lambda: type("E", (), {"warm_up": lambda self: calls.append(1)})())
    main.warm_up()
    assert calls == [1]

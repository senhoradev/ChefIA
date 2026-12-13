"""Sugestões da TACO perdoam erro de digitação, mas só sugerem: quem confirma é o usuário."""
import pytest

from app.services.nutrition import Food, FoodTable, _edit_distance


@pytest.fixture
def table():
    return FoodTable(
        [
            Food(1, "Tomate, salada", "Verduras", 21, 0.8, 0.2, 5, 1),
            Food(2, "Cebola, crua", "Verduras", 39, 1.7, 0.1, 8.9, 2),
            Food(3, "Amido de milho", "Cereais", 361, 0.6, 0.1, 87, 1),
            Food(4, "Frango, filé", "Carnes", 160, 30, 4, 0, 0),
        ]
    )


@pytest.mark.parametrize("a,b,dist", [("tomat", "tomate", 1), ("tomtae", "tomate", 1), ("abc", "abc", 0), ("", "ab", 2), ("ab", "", 2)])
def test_edit_distance(a, b, dist):
    assert _edit_distance(a, b) == dist


@pytest.mark.parametrize("typed,expected", [("tomat", "Tomate, salada"), ("tomtae", "Tomate, salada"), ("cebolla", "Cebola, crua"), ("amito", "Amido de milho")])
def test_suggest_fixes_a_typo(table, typed, expected):
    assert table.suggest(typed)[0][0].name == expected


def test_typo_is_never_an_automatic_match(table):
    assert table.match("tomat") is None


@pytest.mark.parametrize("word", ["notebook", "gasolina", "pneu", "mesa"])
def test_non_food_words_get_no_suggestion(table, word):
    assert all(score < 0.45 for _, score in table.suggest(word))


def test_short_words_are_not_corrected(table):
    assert table._fix_typos(["tom"]) == ["tom"]


def test_check_endpoint_suggests_for_a_typo(client):
    body = client.post("/foods/check", json={"ingredients": [{"name": "cebolla", "grams": 100}]}).json()
    item = body["items"][0]
    assert body["all_found"] is False
    assert [s["name"] for s in item["suggestions"]] == ["Cebola, crua"]


@pytest.fixture
def pantry():
    return FoodTable(
        [
            Food(1, "Tomate, salada", "Verduras", 21, 0.8, 0.2, 5, 1),
            Food(2, "Alho, cru", "Verduras", 113, 7, 0.2, 23, 4),
            Food(3, "Cebola, crua", "Verduras", 39, 1.7, 0.1, 8.9, 2),
            Food(4, "Cenoura, crua", "Verduras", 34, 1.3, 0.2, 7.7, 3),
        ]
    )


@pytest.mark.parametrize(
    "written,expected",
    [
        ("Tomate salada cru picado", "Tomate, salada"),  # caso real do Gemini
        ("Alho picado", "Alho, cru"),
        ("Cenoura ralada", "Cenoura, crua"),
        ("Cebola cortada em cubos", "Cebola, crua"),
    ],
)
def test_preparation_words_do_not_stop_a_food_from_matching(pantry, written, expected):
    assert pantry.match(written).name == expected


def test_only_preparation_words_match_nothing(pantry):
    assert pantry.search("picado ralado") == []


def test_cooking_state_still_picks_the_right_row():
    table = FoodTable(
        [
            Food(1, "Frango, peito, cru", "Carnes", 120, 20, 4, 0, 0),
            Food(2, "Frango, peito, cozido", "Carnes", 160, 30, 3, 0, 0),
        ]
    )
    assert table.match("frango cozido").name == "Frango, peito, cozido"
    assert table.match("frango cru").name == "Frango, peito, cru"


def test_a_different_cooking_state_does_not_count_as_the_same_food():
    table = FoodTable([Food(1, "Frango, peito, grelhado", "Carnes", 160, 30, 3, 0, 0)])
    assert table.match("frango frito") is None
    assert table.match("frango grelhada").name == "Frango, peito, grelhado"


def test_a_part_of_the_egg_is_only_chosen_when_asked():
    table = FoodTable(
        [
            Food(1, "Ovo, de galinha, gema, cozida", "Ovos", 352, 16, 30, 1, 0),
            Food(2, "Ovo, de galinha, inteiro, cozido", "Ovos", 146, 13, 9.5, 0.6, 0),
        ]
    )
    assert table.match("ovo de galinha cozido").name == "Ovo, de galinha, inteiro, cozido"
    assert table.match("gema cozida").name == "Ovo, de galinha, gema, cozida"

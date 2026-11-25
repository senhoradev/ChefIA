import pytest

from app.services.nutrition import _to_float, normalize, tokens


def test_normalize_remove_acentos_e_pontuacao():
    assert normalize("Feijão, carioca; COZIDO!") == "feijao carioca cozido"


def test_tokens_remove_stopwords_e_plural():
    assert tokens("ovos de galinha") == ["ovo", "galinha"]


@pytest.mark.parametrize("raw,expected", [("12,5", 12.5), ("Tr", 0.0), ("NA", 0.0), ("*", 0.0), (None, 0.0)])
def test_valores_nao_numericos_da_taco_viram_zero(raw, expected):
    assert _to_float(raw) == expected


def test_busca_so_com_stopwords_nao_devolve_nada(foods):
    assert foods.search("de da o") == []


def test_busca_prefere_estado_citado(foods):
    best, _ = foods.search("peito de frango grelhado")[0]
    assert best.id == 2


def test_match_exige_correspondencia_minima(foods):
    assert foods.match("peito de frango cru").id == 1
    assert foods.match("creme de leite") is None


def test_calculo_de_macros_por_gramas_e_porcao(foods):
    report = foods.calculate([("peito de frango cru", 200), ("cebola", 100)], servings=2)
    # 200 g de frango cru: 240 kcal, 40 g P, 8 g G. 100 g de cebola: 40 kcal, 2 g P, 9 g C.
    assert report.total.calories_kcal == 280
    assert report.total.protein_g == 42
    assert report.total.carbs_g == 9
    assert report.per_serving.protein_g == 21
    assert report.unmatched == []


def test_itens_sem_correspondencia_ficam_fora_dos_totais(foods):
    report = foods.calculate([("peito de frango cru", 100), ("creme de leite", 100)], servings=1)
    assert report.unmatched == ["creme de leite"]
    assert report.total.protein_g == 20
    assert report.items[1].macros is None

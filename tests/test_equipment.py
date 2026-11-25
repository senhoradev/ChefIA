from app.schemas.recipe import Equipment


def test_catalogo_lista_os_dois_equipamentos(equipment):
    ids = {e.id for e in equipment.list_all()}
    assert ids == {Equipment.airfryer, Equipment.pressure_cooker}


def test_cada_equipamento_tem_notas_de_uso(equipment):
    assert equipment.notes(Equipment.airfryer) and equipment.notes(Equipment.pressure_cooker)


def test_texto_do_prompt_traz_faixas_de_tempo(equipment):
    text = equipment.as_prompt_text(Equipment.airfryer)
    assert "Airfryer" in text and "180-180 °C" in text and "18-22 min" in text


def test_panela_de_pressao_descreve_pressao_em_vez_de_temperatura(equipment):
    text = equipment.as_prompt_text(Equipment.pressure_cooker)
    assert "pressão alta" in text

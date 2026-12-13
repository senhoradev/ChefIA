def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["llm_provider"] == "mock" and body["foods_loaded"] == 5


def test_busca_de_alimentos(client):
    items = client.get("/foods/search", params={"q": "frango"}).json()
    assert items and "Frango" in items[0]["name"]
    assert {"protein_g", "calories_kcal"} <= items[0]["per_100g"].keys()


def test_busca_exige_dois_caracteres(client):
    assert client.get("/foods/search", params={"q": "a"}).status_code == 422


def test_lista_de_equipamentos(client):
    data = client.get("/equipment").json()
    assert {e["id"] for e in data} == {"airfryer", "pressure_cooker"}


def test_adapt_calcula_nutricao_da_versao_final(client, adapt_payload):
    res = client.post("/recipes/adapt", json=adapt_payload)
    assert res.status_code == 200
    body = res.json()
    # frango 400 g (80 g P) + cebola 100 g (2 g P) + iogurte 100 g (4 g P) = 86 g; 2 porções = 43 g
    assert body["nutrition"]["per_serving"]["protein_g"] == 43
    assert body["nutrition"]["unmatched"] == []
    assert body["goal_check"]["protein_ok"] is True
    assert body["generated_by"] == "mock"
    assert [s["order"] for s in body["steps"]] == [1, 2, 3, 4]


def test_adapt_avisa_quando_meta_nao_e_atingida(client, adapt_payload):
    adapt_payload["goal"]["protein_g_per_serving"] = 90
    body = client.post("/recipes/adapt", json=adapt_payload).json()
    assert body["goal_check"]["protein_ok"] is False
    assert any("Meta de proteína" in w for w in body["warnings"])


def test_adapt_rejeita_meta_extrema(client, adapt_payload):
    adapt_payload["goal"]["calories_kcal_per_serving"] = 50
    assert client.post("/recipes/adapt", json=adapt_payload).status_code == 422


def test_adapt_rejeita_equipamento_desconhecido(client, adapt_payload):
    adapt_payload["equipment"] = "forno"
    assert client.post("/recipes/adapt", json=adapt_payload).status_code == 422


def test_audio_gera_arquivo_wav(client, engine, adapt_payload):
    recipe_id = client.post("/recipes/adapt", json=adapt_payload).json()["id"]
    res = client.post(f"/recipes/{recipe_id}/audio")
    assert res.status_code == 200
    assert res.json()["audio_url"] == f"/static/audio/{recipe_id}.wav"
    wav = (engine.audio_dir / f"{recipe_id}.wav").read_bytes()
    assert wav[:4] == b"RIFF"
    assert client.get(f"/recipes/{recipe_id}").json()["audio_url"] is not None


def test_audio_de_receita_inexistente_da_404(client):
    assert client.post("/recipes/nao-existe/audio").status_code == 404


def test_roteiro_do_audio_numera_os_passos(client, engine, adapt_payload):
    recipe = engine.get(client.post("/recipes/adapt", json=adapt_payload).json()["id"])
    script = engine.narration_script(recipe)
    assert "Passo 1 de 4." in script and "Passo 4 de 4." in script and script.endswith("Bom apetite.")


def test_docs_usa_tema_e_openapi_documenta_endpoints(client):
    html = client.get("/docs").text
    assert "swagger-theme.css" in html
    paths = client.get("/openapi.json").json()["paths"]
    assert "/recipes/adapt" in paths and "/recipes/{recipe_id}/audio" in paths


def test_tema_xp_usa_fonte_do_sistema_e_cantos_retos(client):
    css = client.get("/static/css/swagger-theme.css").text
    assert "Tahoma" in css and "border-radius: 0" in css
    assert "Silkscreen" not in css and "Chakra" not in css
    assert client.get("/").status_code == 200


def test_pagina_tem_conversa_historico_e_avaliacao(client):
    html = client.get("/").text
    assert 'id="conversation"' in html
    assert all(path in html for path in ("/refine", "/history", "/evaluation"))


def test_pagina_valida_ingredientes_antes_de_enviar(client):
    html = client.get("/").text
    assert "function ingredientProblem()" in html and "ingredientProblem();" in html
    assert ".filter(i => i.name && i.grams > 0)" in html


def test_pagina_e_arquivos_estaticos_sempre_conferem_se_mudaram(client):
    for path in ("/", "/static/css/theme.css", "/static/demo/demo.js"):
        assert client.get(path).headers["cache-control"] == "no-cache"
    assert "cache-control" not in client.get("/health").headers


def test_pagina_confere_todos_os_campos_e_guarda_o_formulario(client):
    html = client.get("/").text
    assert "function formProblem()" in html and "pelo menos 3 letras" in html
    assert "sessionStorage" in html and "restoreDraft()" in html
    assert "altere os números lá em cima" in html


def test_numero_escrito_pelo_modelo_no_passo_e_removido(engine, adapt_payload, monkeypatch):
    from app.schemas.recipe import AdaptRequest

    original = engine.llm.generate_recipe

    def numbered(ctx):
        draft = original(ctx)
        prefixes = ["1. ", "2) ", "Passo 3: ", ""]
        for step, prefix in zip(draft.steps, prefixes):
            step.text = prefix + step.text
        return draft

    monkeypatch.setattr(engine.llm, "generate_recipe", numbered)
    recipe = engine.adapt(AdaptRequest(**adapt_payload))
    assert [s.text[0].isdigit() or s.text.lower().startswith("passo") for s in recipe.steps] == [False] * 4
    assert "Passo 1 de 4. Refogue" in engine.narration_script(recipe)

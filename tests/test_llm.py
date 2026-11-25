from app.schemas.recipe import AdaptRequest
from app.services.llm import MockLLMClient, RecipeContext, build_prompt


def _ctx(engine, payload) -> RecipeContext:
    req = AdaptRequest(**payload)
    base = engine.foods.calculate([(i.name, i.grams) for i in req.ingredients], req.servings)
    return RecipeContext(req, base, engine.equipment.label(req.equipment),
                         engine.equipment.as_prompt_text(req.equipment))


def test_prompt_inclui_meta_macros_base_e_equipamento(engine, adapt_payload):
    prompt = build_prompt(_ctx(engine, adapt_payload))
    assert "40 g de proteína" in prompt
    assert "peito de frango cru: 400 g" in prompt
    assert "Panela de pressão elétrica" in prompt
    assert "NÃO calcula macros" in prompt


def test_mock_troca_creme_de_leite(engine, adapt_payload):
    draft = MockLLMClient().generate_recipe(_ctx(engine, adapt_payload))
    names = [i.name for i in draft.ingredients]
    assert "iogurte natural desnatado" in names and "creme de leite" not in names
    assert draft.substitutions[0].original == "creme de leite"

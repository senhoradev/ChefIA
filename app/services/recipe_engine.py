import re
import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from app.schemas.recipe import (
    AdaptRequest,
    AudioResponse,
    ConversationHistory,
    ConversationTurn,
    EvaluationReport,
    FoodSuggestion,
    Goal,
    GoalCheck,
    IngredientCheck,
    IngredientIn,
    Macros,
    RecipeDraft,
    RecipeResponse,
    RecipeStep,
    Timings,
)
from app.services.equipment import EquipmentCatalog
from app.services.evaluation import equipment_issues, evaluate_recipe, grounding_metric
from app.services.guard import REFUSAL, DomainGuard
from app.services.knowledge import KnowledgeBase
from app.services.llm import LLMClient, LLMError, RecipeContext, build_prompt
from app.services.nli import NLIModel
from app.services.nutrition import MATCH_THRESHOLD, FoodTable
from app.services.tts import TTSClient

DISCLAIMER = (
    "Valores estimados com a tabela TACO, no peso e estado (cru ou cozido) informados. "
    "Não substitui orientação de nutricionista. Aves e carnes devem atingir pelo menos 74 °C no centro."
)

STEP_NUMBER = re.compile(r"^\s*(passo\s*)?\d+\s*[.)\-:º°]*\s*", re.IGNORECASE)  # "1. ", "2) ", "Passo 3: "
PROTEIN_TOLERANCE = 0.95
CALORIES_TOLERANCE = 0.10
MAX_CONTEXT_TURNS = 4  # pedidos recentes que entram no prompt de um ajuste
SUGGESTIONS = 2  # alimentos da TACO oferecidos no lugar de um ingrediente desconhecido
SUGGESTION_MIN_SCORE = 0.45  # abaixo disso a sugestão não tem relação com o que foi digitado
CONTEXT_CHUNKS = 6  # alimentos da TACO que entram no prompt como contexto


class RecipeNotFound(KeyError):
    pass


class OutOfScope(ValueError):
    """O pedido não segue: o texto está fora do domínio ou há ingrediente fora da TACO."""

    def __init__(self, message: str, unmatched: list[str] | None = None, layer: str = "taco"):
        super().__init__(message)
        self.unmatched = unmatched or []
        self.layer = layer  # quem recusou: "bert", "gemini" ou "taco"


@dataclass
class _Stats:
    """Tempos de uma geração, acumulados entre a 1ª tentativa e a correção."""

    taco_ms: float = 0.0
    llm_ms: float = 0.0
    llm_calls: int = 0
    cache_hits: int = 0
    correction_skipped: bool = False
    guard_ms: float = 0.0
    knowledge_ms: float = 0.0


def evaluate_goal(per_serving: Macros, goal: Goal) -> GoalCheck:
    protein_delta = round(per_serving.protein_g - goal.protein_g_per_serving, 1)
    check = GoalCheck(
        protein_ok=per_serving.protein_g >= goal.protein_g_per_serving * PROTEIN_TOLERANCE,
        protein_delta_g=protein_delta,
    )
    if goal.calories_kcal_per_serving:
        target = goal.calories_kcal_per_serving
        delta = round(per_serving.calories_kcal - target, 1)
        check.calories_delta_kcal = delta
        check.calories_ok = abs(delta) <= target * CALORIES_TOLERANCE
    return check


def goal_feedback(per_serving: Macros, goal: Goal, check: GoalCheck) -> str | None:
    """Texto de correção para o LLM quando a versão gerada errou a meta."""
    parts = []
    if not check.protein_ok:
        parts.append(
            f"a receita entrega {per_serving.protein_g:g} g de proteína por porção e a meta é "
            f"{goal.protein_g_per_serving:g} g: aumente a proteína magra (ex.: mais peito de frango, "
            "claras, iogurte desnatado) ou troque ingredientes gordurosos"
        )
    if check.calories_ok is False:
        direction = "reduza" if check.calories_delta_kcal > 0 else "aumente"
        parts.append(
            f"a receita entrega {per_serving.calories_kcal:g} kcal por porção e a meta é "
            f"{goal.calories_kcal_per_serving:g} kcal: {direction} as calorias"
        )
    if not parts:
        return None
    return "A tentativa anterior errou a meta: " + "; ".join(parts) + "."


def build_warnings(
    unmatched: list[str],
    check: GoalCheck,
    per_serving: Macros | None = None,
    goal: Goal | None = None,
    issues: list[str] | None = None,
) -> list[str]:
    warnings = []
    if unmatched:
        warnings.append(
            "Sem correspondência na TACO: "
            + ", ".join(unmatched)
            + ". Esses itens ficaram fora dos totais."
        )
    if not check.protein_ok:
        warnings.append(
            f"Meta de proteína não atingida: faltam {abs(check.protein_delta_g):g} g por porção"
            + (
                f" ({per_serving.protein_g:g} g de {goal.protein_g_per_serving:g} g)."
                if per_serving and goal
                else "."
            )
        )
    if check.calories_ok is False:
        warnings.append(
            f"Calorias fora da meta em {check.calories_delta_kcal:+g} kcal por porção."
        )
    for issue in issues or []:
        warnings.append(f"Fora das faixas do equipamento: {issue}.")
    return warnings


class RecipeEngine:
    def __init__(
        self,
        foods: FoodTable,
        equipment: EquipmentCatalog,
        llm: LLMClient,
        tts: TTSClient,
        audio_dir: Path,
        correction_budget_s: float | None = 25.0,
        cache_size: int = 64,
        guard: DomainGuard | None = None,
        knowledge: KnowledgeBase | None = None,
        nli: NLIModel | None = None,
        context_max_distance: float = 1.0,
    ):
        self.foods = foods
        self.equipment = equipment
        self.llm = llm
        self.tts = tts
        self.audio_dir = Path(audio_dir)
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        self.correction_budget_s = correction_budget_s  # None: sempre pede a correção
        self.cache_size = cache_size  # 0: sem cache
        self._recipes: dict[str, RecipeResponse] = {}
        self._requests: dict[str, AdaptRequest] = {}
        self._draft_cache: OrderedDict[tuple[int, str], RecipeDraft] = OrderedDict()
        self._cache_lock = threading.Lock()
        self.guard = guard  # None: sem guarda de domínio no texto livre
        self.knowledge = knowledge  # None: sem contexto do ChromaDB no prompt
        self.nli = nli  # None: avaliação sem a métrica de sustentação
        self.context_max_distance = context_max_distance

    def adapt(
        self,
        req: AdaptRequest,
        parent: RecipeResponse | None = None,
        instruction: str | None = None,
    ) -> RecipeResponse:
        started = perf_counter()
        stats = _Stats()
        self._check_domain(instruction or req.recipe_text, stats)  # camadas 1 e 2
        base = self._calculate(req.ingredients, req.servings, stats)
        unknown = [item.name for item in base.items if item.macros is None]
        if unknown:  # nada é inventado: cada ingrediente precisa existir na TACO
            raise OutOfScope(self._unknown_message(unknown, len(base.items)), unknown)
        context = self._context(req, instruction, stats)
        ctx = RecipeContext(
            request=req,
            base_nutrition=base,
            equipment_label=self.equipment.label(req.equipment),
            guidelines_text=self.equipment.as_prompt_text(req.equipment),
            previous_recipe=self._summary(parent) if parent else None,
            instructions=self._recent_instructions(parent, instruction) if instruction else [],
            knowledge=context,
        )
        draft, nutrition, check = self._generate(ctx, req, stats)
        dropped = list(nutrition.unmatched)
        if dropped:  # o modelo incluiu alimento que não está na TACO: ele sai da receita
            draft.ingredients = [i for i in draft.ingredients if i.name not in dropped]
            nutrition = nutrition.model_copy(
                update={"items": [i for i in nutrition.items if i.macros is not None], "unmatched": []}
            )
            if not draft.ingredients:
                raise LLMError("O modelo só usou alimentos que não estão na TACO.")
        issues = equipment_issues(draft.steps, req.equipment, self.equipment)
        notes = [f"Removido da receita: {name} não está na tabela TACO." for name in dropped]
        if stats.correction_skipped:
            notes.append(
                f"A correção automática não foi pedida: o modelo levou {stats.llm_ms / 1000:.1f} s "
                f"e o limite é {self.correction_budget_s:g} s."
            )
        recipe_id = uuid.uuid4().hex[:10]
        self._requests[recipe_id] = req
        timings = Timings(
            total_ms=round((perf_counter() - started) * 1000, 1),
            taco_ms=round(stats.taco_ms, 1),
            llm_ms=round(stats.llm_ms, 1),
            llm_calls=stats.llm_calls,
            cache_hits=stats.cache_hits,
            correction_skipped=stats.correction_skipped,
            guard_ms=round(stats.guard_ms, 1),
            knowledge_ms=round(stats.knowledge_ms, 1),
        )

        recipe = RecipeResponse(
            id=recipe_id,
            title=draft.title,
            equipment=req.equipment,
            equipment_label=ctx.equipment_label,
            servings=req.servings,
            parent_id=parent.id if parent else None,
            instruction=instruction,
            timings=timings,
            ingredients=draft.ingredients,
            substitutions=draft.substitutions,
            steps=[
                RecipeStep(order=n, text=STEP_NUMBER.sub("", s.text).strip() or s.text, minutes=s.minutes)
                for n, s in enumerate(draft.steps, start=1)
            ],
            equipment_notes=draft.equipment_notes,
            nutrition=nutrition,
            goal_check=check,
            warnings=build_warnings(nutrition.unmatched, check, nutrition.per_serving, req.goal, issues) + notes,
            disclaimer=DISCLAIMER,
            generated_by=self.llm.name,
            context=context,
        )
        self._recipes[recipe.id] = recipe
        return recipe

    def _attempt(self, ctx: RecipeContext, req: AdaptRequest, stats: _Stats):
        draft = self._call_llm(ctx, stats)
        if not draft.ingredients or not draft.steps:
            raise LLMError("O modelo devolveu uma receita sem ingredientes ou sem passos.")
        nutrition = self._calculate(draft.ingredients, req.servings, stats)
        return draft, nutrition, evaluate_goal(nutrition.per_serving, req.goal)

    def _generate(self, ctx: RecipeContext, req: AdaptRequest, stats: _Stats):
        """Gera a receita; se errar a meta ou o equipamento, pede uma correção ao LLM."""
        best = self._attempt(ctx, req, stats)
        feedback = self._feedback(best, req)
        if feedback and self._over_budget(stats):
            stats.correction_skipped = True  # uma 2ª chamada lenta dobraria a espera
        elif feedback:
            ctx.feedback = feedback
            try:
                retry = self._attempt(ctx, req, stats)
            except LLMError:
                return best
            # fica com a tentativa com menos problemas de equipamento e mais perto da meta
            if self._rank(retry, req) < self._rank(best, req):
                best = retry
        return best

    def _check_domain(self, text: str, stats: _Stats) -> None:
        if self.guard is None:
            return
        result = self.guard.check(text)
        stats.guard_ms += result.elapsed_ms
        if not result.allowed:
            raise OutOfScope(REFUSAL, layer=result.layer)

    def _context(self, req: AdaptRequest, instruction: str | None, stats: _Stats) -> list[str]:
        """Passo 3: alimentos da TACO parecidos com o pedido, buscados no ChromaDB."""
        if self.knowledge is None:
            return []
        start = perf_counter()
        query = ". ".join([instruction or req.recipe_text, ", ".join(i.name for i in req.ingredients)])
        chunks = self.knowledge.search(query, k=CONTEXT_CHUNKS)
        stats.knowledge_ms += (perf_counter() - start) * 1000
        return [c.text for c in chunks if c.distance <= self.context_max_distance]

    def _over_budget(self, stats: _Stats) -> bool:
        return self.correction_budget_s is not None and stats.llm_ms > self.correction_budget_s * 1000

    def _calculate(self, ingredients, servings: int, stats: _Stats):
        start = perf_counter()
        try:
            return self.foods.calculate([(i.name, i.grams) for i in ingredients], servings)
        finally:
            stats.taco_ms += (perf_counter() - start) * 1000

    def _call_llm(self, ctx: RecipeContext, stats: _Stats) -> RecipeDraft:
        """Chama o modelo, ou reaproveita a resposta de um prompt idêntico já respondido."""
        key = (id(self.llm), build_prompt(ctx))
        with self._cache_lock:
            cached = self._draft_cache.get(key)
            if cached is not None:
                self._draft_cache.move_to_end(key)
        if cached is not None:
            stats.cache_hits += 1
            return cached.model_copy(deep=True)

        start = perf_counter()
        try:
            draft = self.llm.generate_recipe(ctx)
        finally:
            stats.llm_ms += (perf_counter() - start) * 1000
            stats.llm_calls += 1
        if self.cache_size > 0 and draft.ingredients and draft.steps:
            with self._cache_lock:
                self._draft_cache[key] = draft.model_copy(deep=True)
                while len(self._draft_cache) > self.cache_size:
                    self._draft_cache.popitem(last=False)
        return draft

    def _issues(self, attempt, req: AdaptRequest) -> list[str]:
        return equipment_issues(attempt[0].steps, req.equipment, self.equipment)

    def _rank(self, attempt, req: AdaptRequest) -> tuple[int, float]:
        problems = len(self._issues(attempt, req)) + len(attempt[1].unmatched)
        return problems, abs(attempt[2].protein_delta_g)

    def _feedback(self, attempt, req: AdaptRequest) -> str | None:
        goal = goal_feedback(attempt[1].per_serving, req.goal, attempt[2])
        issues = self._issues(attempt, req)
        equipment = (
            "A tentativa anterior saiu das faixas do equipamento: " + "; ".join(issues) + "."
            if issues
            else None
        )
        unknown = attempt[1].unmatched
        foods = (
            "A tentativa anterior usou alimentos que não estão na TACO: " + ", ".join(unknown)
            + ". Use apenas alimentos comuns."
            if unknown
            else None
        )
        return " ".join(part for part in (goal, equipment, foods) if part) or None

    @staticmethod
    def _unknown_message(names: list[str], total: int) -> str:
        if len(names) == total:
            return (
                "Nenhum ingrediente foi encontrado na tabela TACO. O ChefIA só adapta receitas "
                "feitas com alimentos: confira os nomes dos ingredientes."
            )
        return (
            "Ingredientes que não estão na tabela TACO: " + ", ".join(names)
            + ". Troque cada um por um alimento da TACO ou remova da lista "
            "(POST /foods/check mostra sugestões)."
        )

    def check_ingredients(self, ingredients: list[IngredientIn]) -> list[IngredientCheck]:
        """Para cada ingrediente: o alimento da TACO achado, ou até 2 sugestões quando não existe."""
        checks = []
        for ing in ingredients:
            results = [
                FoodSuggestion(id=f.id, name=f.name, score=score)
                for f, score in self.foods.search(ing.name, limit=SUGGESTIONS + 1)
            ]
            if results and results[0].score >= MATCH_THRESHOLD:
                checks.append(IngredientCheck(name=ing.name, grams=ing.grams, found=True, food=results[0]))
            else:
                typo_aware = [
                    FoodSuggestion(id=f.id, name=f.name, score=score)
                    for f, score in self.foods.suggest(ing.name, limit=SUGGESTIONS + 1)
                ]
                near = [x for x in typo_aware if x.score >= SUGGESTION_MIN_SCORE][:SUGGESTIONS]
                checks.append(IngredientCheck(name=ing.name, grams=ing.grams, found=False, suggestions=near))
        return checks

    def get(self, recipe_id: str) -> RecipeResponse:
        try:
            return self._recipes[recipe_id]
        except KeyError:
            raise RecipeNotFound(recipe_id) from None

    @staticmethod
    def narration_script(recipe: RecipeResponse) -> str:
        n = recipe.servings
        portions = f"{n} porção" if n == 1 else f"{n} porções"
        ingredients = ", ".join(f"{i.grams:g} gramas de {i.name}" for i in recipe.ingredients)
        parts = [
            f"{recipe.title}. Preparo na {recipe.equipment_label}, para {portions}.",
            f"Ingredientes: {ingredients}.",
        ]
        total = len(recipe.steps)
        for step in recipe.steps:
            line = f"Passo {step.order} de {total}. {STEP_NUMBER.sub('', step.text)}"
            if step.minutes:
                line += f" Tempo: {step.minutes} minutos."
            parts.append(line)
        parts.append("Bom apetite.")
        return "\n\n".join(parts)

    def generate_audio(self, recipe_id: str) -> AudioResponse:
        recipe = self.get(recipe_id)
        script = self.narration_script(recipe)
        path = self.audio_dir / f"{recipe.id}.wav"
        if not (recipe.audio_url and path.exists()):  # áudio já gerado: não chama a voz de novo
            path.write_bytes(self.tts.synthesize(script))
        url = f"/static/audio/{recipe.id}.wav"
        recipe.audio_url = url
        return AudioResponse(recipe_id=recipe.id, audio_url=url, script_chars=len(script))

    # ---------- conversa e avaliação ----------

    def refine(self, recipe_id: str, instruction: str, goal: Goal | None = None) -> RecipeResponse:
        """Ajusta uma receita já gerada com um novo pedido, mantendo o contexto da conversa."""
        parent = self.get(recipe_id)
        previous = self._requests[recipe_id]
        req = AdaptRequest(
            recipe_text=previous.recipe_text,
            equipment=previous.equipment,
            servings=previous.servings,
            goal=goal or previous.goal,
            ingredients=[
                IngredientIn(name=i.name.strip()[:80], grams=min(max(i.grams, 1), 5000))
                for i in parent.ingredients
            ],
        )
        return self.adapt(req, parent=parent, instruction=instruction)

    def chain(self, recipe_id: str) -> list[RecipeResponse]:
        """Da primeira receita da conversa até a pedida, em ordem."""
        chain = [self.get(recipe_id)]
        while chain[-1].parent_id:
            chain.append(self.get(chain[-1].parent_id))
        return chain[::-1]

    def history(self, recipe_id: str) -> ConversationHistory:
        return ConversationHistory(
            recipe_id=recipe_id,
            turns=[
                ConversationTurn(
                    recipe_id=r.id,
                    parent_id=r.parent_id,
                    instruction=r.instruction,
                    title=r.title,
                    protein_g_per_serving=r.nutrition.per_serving.protein_g,
                    calories_kcal_per_serving=r.nutrition.per_serving.calories_kcal,
                )
                for r in self.chain(recipe_id)
            ],
        )

    def _recent_instructions(self, parent: RecipeResponse | None, instruction: str) -> list[str]:
        """Limita o contexto: só os últimos pedidos da conversa entram no prompt."""
        earlier = [r.instruction for r in self.chain(parent.id) if r.instruction] if parent else []
        return earlier[-(MAX_CONTEXT_TURNS - 1):] + [instruction]

    @staticmethod
    def _summary(recipe: RecipeResponse) -> str:
        ingredients = ", ".join(f"{i.grams:g} g de {i.name}" for i in recipe.ingredients)
        steps = " | ".join(s.text[:120] for s in recipe.steps[:8])
        return f"{recipe.title}. Ingredientes: {ingredients}. Passos: {steps}"

    def warm_up(self) -> None:
        """Carrega os modelos locais (BERT e NLI) antes do primeiro pedido, que senão leva segundos a mais."""
        if self.knowledge:
            self.knowledge.search("frango", k=1)
        if self.nli:
            self.nli.predict("Frango tem proteína.", "Frango tem proteína.")

    def evaluate(self, recipe_id: str) -> EvaluationReport:
        recipe = self.get(recipe_id)
        grounding = grounding_metric(recipe, self.foods, self.nli) if self.nli else None
        return evaluate_recipe(recipe, self.equipment, grounding)

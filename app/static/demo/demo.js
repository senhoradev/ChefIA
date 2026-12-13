/* ============================================================================
   DEMO DE APRESENTAÇÃO: "A API por dentro"

   Módulo isolado. Nada no app depende dele.
   Para remover: apague a pasta app/static/demo e a linha
   <script src="/static/demo/demo.js"> no final do index.html.

   O que faz: injeta um botão no canto da tela. Ao clicar, abre um pop-up que
   executa a API DE VERDADE (/health, /equipment, /foods/search, /recipes/adapt)
   e anima o caminho dos dados, mostrando o arquivo e a função de cada etapa.
   Os trechos de código abaixo são cópias do projeto, com a linha original.
   ============================================================================ */
(() => {
  "use strict";

  const CSS_URL = "/static/demo/demo.css";
  const FALLBACK_PAYLOAD = {
    recipe_text: "Strogonoff de frango cremoso",
    equipment: "pressure_cooker",
    servings: 2,
    goal: { protein_g_per_serving: 45, calories_kcal_per_serving: 300 },
    ingredients: [
      { name: "peito de frango cru", grams: 400 },
      { name: "cebola", grams: 80 },
      { name: "tomate", grams: 100 },
      { name: "creme de leite", grams: 100 },
    ],
  };

  /* ---------------------------------------------------------------- utilitários */

  const h = (tag, attrs = {}, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === "class") n.className = v;
      else if (k === "text") n.textContent = v;
      else if (k === "html") n.innerHTML = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else if (v !== false && v != null) n.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) if (kid != null && kid !== false) n.append(kid);
    return n;
  };

  const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const fmt = (n, d = 1) => Number(n).toLocaleString("pt-BR", { maximumFractionDigits: d });
  const delay = (node, i, gap = 70, max = 1600) => {
    node.style.animationDelay = Math.min(i * gap, max) + "ms";
    return node;
  };

  const CODE_RE = /(#.*$|\/\/.*$)|("(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`[^`\n]*`)|\b(def|class|return|if|else|elif|for|in|try|except|raise|from|import|not|and|or|None|True|False|self|async|await|const|let|function|new|throw|catch)\b|\b(\d+(?:\.\d+)?)\b/g;
  const hiCode = (line) =>
    esc(line).replace(CODE_RE, (m, c, s, k) =>
      c ? `<i class="c">${m}</i>` : s ? `<i class="s">${m}</i>` : k ? `<i class="k">${m}</i>` : `<i class="n">${m}</i>`);

  const JSON_RE = /("(?:[^"\\]|\\.)*")(\s*:)?|\b(true|false|null)\b|(-?\d+(?:\.\d+)?)/g;
  const hiJson = (line) =>
    esc(line).replace(JSON_RE, (m, s, colon) =>
      s ? (colon ? `<i class="k">${s}</i>${colon}` : `<i class="s">${s}</i>`) : `<i class="n">${m}</i>`);

  const jsonBlock = (obj) => {
    const pre = h("pre", { class: "dm-json" });
    JSON.stringify(obj, null, 2).split("\n").forEach((ln, i) => pre.append(delay(h("span", { class: "l", html: hiJson(ln) }), i, 30, 1400)));
    return pre;
  };

  const fetchJson = (url) => fetch(url).then((r) => (r.ok ? r.json() : null)).catch(() => null);

  async function postAdapt(body) {
    const t = performance.now();
    try {
      const res = await fetch("/recipes/adapt", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      let data = null;
      try { data = await res.json(); } catch { /* corpo vazio */ }
      return { ok: res.ok, status: res.status, data, ms: Math.round(performance.now() - t) };
    } catch (e) {
      return { ok: false, status: 0, data: { detail: "Sem resposta do servidor: " + e.message }, ms: Math.round(performance.now() - t) };
    }
  }

  const apiError = (r) => {
    const d = r.data && r.data.detail;
    if (Array.isArray(d)) return d.map((x) => `${(x.loc || []).slice(1).join(" > ")}: ${x.msg}`);
    return [d || `Erro ${r.status}`];
  };

  /* ---------------------------------------------------------------- trechos de código (cópias do projeto) */

  const CODE = {
    payload: {
      file: "app/static/index.html", fn: "payload()", start: 109, hl: [[3, 9]],
      text: `function payload() {
  const calories = $("#calories").value;
  return {
    recipe_text: $("#recipe").value.trim(),
    equipment: $("#equipment").value,
    servings: Number($("#servings").value),
    goal: {
      protein_g_per_serving: Number($("#protein").value),
      calories_kcal_per_serving: calories ? Number(calories) : null,
    },`,
    },
    fetch: {
      file: "app/static/index.html", fn: "submit → fetch()", start: 256, hl: [[1, 1], [4, 4]],
      text: `    const res = await fetch("/recipes/adapt", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(lastPayload),
    });`,
    },
    route: {
      file: "app/api/routes/recipes.py", fn: "adapt_recipe()", start: 21, hl: [[1, 3]],
      text: `def adapt_recipe(req: AdaptRequest, engine: RecipeEngine = Depends(get_engine)):
    try:
        return engine.adapt(req)
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc`,
    },
    deps: {
      file: "app/dependencies.py", fn: "get_engine()", start: 19, hl: [[5, 9]],
      text: `@lru_cache
def get_engine() -> RecipeEngine:
    s = get_settings()

    llm: LLMClient = MockLLMClient()
    if s.llm_provider == "gemini":
        llm = GeminiLLMClient(
            _require_key(s.gemini_api_key, "LLM_PROVIDER"), s.gemini_text_model, timeout_s=s.gemini_timeout_seconds
        )

    tts: TTSClient = MockTTSClient()
    if s.tts_provider == "gemini":
        tts = GeminiTTSClient(
            _require_key(s.gemini_api_key, "TTS_PROVIDER"), s.gemini_tts_model, s.gemini_tts_voice,
            timeout_s=s.gemini_timeout_seconds,
        )`,
    },
    validate: {
      file: "app/schemas/recipe.py", fn: "AdaptRequest", start: 31, hl: [[3, 4], [8, 8], [11, 12]],
      text: `class AdaptRequest(BaseModel):
    recipe_text: str = Field(
        min_length=3,
        max_length=2000,
        description="Receita tradicional ou ideia de prato a ser adaptada.",
    )
    equipment: Equipment
    servings: int = Field(default=1, ge=1, le=12)
    goal: Goal
    ingredients: list[IngredientIn] = Field(
        min_length=1,
        max_length=30,
        description="Ingredientes disponíveis, com o peso total para todas as porções.",
    )`,
    },
    search: {
      file: "app/services/nutrition.py", fn: "FoodTable.search() / match()", start: 151, hl: [[10, 10], [18, 19], [25, 26]],
      text: `    def search(self, query: str, limit: int = 5) -> list[tuple[Food, float]]:
        q = [tok for tok in tokens(query) if tok not in _PREPARATION]
        if not q:
            return []
        q_set, q_text = set(q), " ".join(q)
        weight = {tok: STATE_WEIGHT if tok in _STATE else 1.0 for tok in q_set}
        total = sum(weight.values())
        scored = []
        for food in self._foods:
            coverage = sum(weight[tok] for tok in q_set & set(food.tokens)) / total
            if coverage == 0:
                continue
            if _PARTS & set(food.tokens) and not q_set & _PARTS:
                coverage *= UNASKED_PART_FACTOR
            food_states = _STATE & set(food.tokens)
            if q_set & _STATE and food_states and not q_set & food_states:
                coverage *= WRONG_STATE_FACTOR
            ratio = SequenceMatcher(None, q_text, " ".join(food.tokens)).ratio()
            scored.append((food, round(0.7 * coverage + 0.3 * ratio, 3)))
        scored.sort(key=lambda pair: (-pair[1], len(pair[0].name)))
        return scored[:limit]

    def match(self, name: str) -> Food | None:
        results = self.search(name, limit=1)
        if results and results[0][1] >= MATCH_THRESHOLD:
            return results[0][0]
        return None`,
    },
    macros: {
      file: "app/services/nutrition.py", fn: "FoodTable.calculate()", start: 184, hl: [[7, 13]],
      text: `        for name, grams in items:
            food = self.match(name)
            if food is None:
                unmatched.append(name)
                details.append(IngredientNutrition(name=name, grams=grams))
                continue
            factor = grams / 100
            values = [
                food.kcal * factor,
                food.protein * factor,
                food.fat * factor,
                food.carbs * factor,
                food.fiber * factor,
            ]
            totals = [t + v for t, v in zip(totals, values)]`,
    },
    prompt: {
      file: "app/services/llm.py", fn: "build_prompt()", start: 56, hl: [[9, 10], [12, 13]],
      text: `    return f"""Receita ou ideia: {req.recipe_text}
Porções: {req.servings}

Meta por porção: {req.goal.protein_g_per_serving:g} g de proteína; {calories_goal}.

Ingredientes disponíveis (peso total para todas as porções):
{ingredients}

Macros por porção calculados com a tabela TACO para os ingredientes acima:
proteína {base.protein_g} g, calorias {base.calories_kcal} kcal, gordura {base.fat_g} g, carboidratos {base.carbs_g} g.

Referências do equipamento:
{ctx.guidelines_text}`,
    },
    mock: {
      file: "app/services/llm.py", fn: "MockLLMClient.generate_recipe()", start: 103, hl: [[6, 8]],
      text: `    def generate_recipe(self, ctx: RecipeContext) -> RecipeDraft:
        req = ctx.request
        ingredients: list[DraftIngredient] = []
        substitutions: list[Substitution] = []
        for item in req.ingredients:
            swap = self._SWAPS.get(item.name.lower().strip())
            if swap:
                ingredients.append(DraftIngredient(name=swap[0], grams=item.grams))
                substitutions.append(
                    Substitution(original=item.name, replacement=swap[0], reason=swap[1])
                )
            else:
                ingredients.append(DraftIngredient(name=item.name, grams=item.grams))`,
    },
    gemini: {
      file: "app/services/llm.py", fn: "GeminiLLMClient.generate_recipe()", start: 182, hl: [[2, 5], [11, 12]],
      text: `        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            response_mime_type="application/json",
            response_schema=RecipeDraft,
            temperature=0.4,
        )
        prompt = build_prompt(ctx)
        # 503/429 são picos de demanda do lado do Google: tenta de novo e,
        # se persistir, cai para o modelo reserva.
        last_exc: Exception | None = None
        for model in (self._model, self.FALLBACK_MODEL):
            for attempt in range(3):
                try:
                    response = self._client.models.generate_content(
                        model=model, contents=prompt, config=config
                    )
                    return RecipeDraft.model_validate_json(response.text)
                except Exception as exc:  # rede, cota, JSON inválido...
                    last_exc = exc
                    if not any(c in str(exc) for c in ("503", "429", "UNAVAILABLE")):
                        raise LLMError(f"Falha ao gerar receita com o Gemini: {exc}") from exc
                    time.sleep(2 ** attempt)`,
    },
    check: {
      file: "app/services/recipe_engine.py", fn: "RecipeEngine._attempt() / _generate()", start: 229, hl: [[5, 6], [11, 15]],
      text: `    def _attempt(self, ctx: RecipeContext, req: AdaptRequest, stats: _Stats):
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
        return best`,
    },
    response: {
      file: "app/services/recipe_engine.py", fn: "RecipeEngine.adapt()", start: 222, hl: [[1, 6]],
      text: `            warnings=build_warnings(nutrition.unmatched, check, nutrition.per_serving, req.goal, issues) + notes,
            disclaimer=DISCLAIMER,
            generated_by=self.llm.name,
        )
        self._recipes[recipe.id] = recipe
        return recipe`,
    },
    screen: {
      file: "app/static/index.html", fn: "submit → renderRecipe()", start: 261, hl: [[3, 3]],
      text: `    const data = await res.json();
    if (!res.ok) throw new Error(formatApiError(data, res.status));
    renderRecipe(data);`,
    },
    audio: {
      file: "app/services/recipe_engine.py", fn: "RecipeEngine.generate_audio()", start: 368, hl: [[3, 6]],
      text: `    def generate_audio(self, recipe_id: str) -> AudioResponse:
        recipe = self.get(recipe_id)
        script = self.narration_script(recipe)
        path = self.audio_dir / f"{recipe.id}.wav"
        if not (recipe.audio_url and path.exists()):  # áudio já gerado: não chama a voz de novo
            path.write_bytes(self.tts.synthesize(script))
        url = f"/static/audio/{recipe.id}.wav"
        recipe.audio_url = url
        return AudioResponse(recipe_id=recipe.id, audio_url=url, script_chars=len(script))`,
    },
  };

  const TREE = [
    ["app/", 0, null], ["main.py", 1, "app/main.py"], ["dependencies.py", 1, "app/dependencies.py"],
    ["api/routes/", 1, null], ["recipes.py", 2, "app/api/routes/recipes.py"], ["catalog.py", 2, "app/api/routes/catalog.py"],
    ["schemas/", 1, null], ["recipe.py", 2, "app/schemas/recipe.py"],
    ["services/", 1, null], ["nutrition.py", 2, "app/services/nutrition.py"], ["equipment.py", 2, "app/services/equipment.py"],
    ["llm.py", 2, "app/services/llm.py"], ["recipe_engine.py", 2, "app/services/recipe_engine.py"], ["tts.py", 2, "app/services/tts.py"],
    ["data/", 1, null], ["taco.csv", 2, "app/data/taco.csv"], ["equipment_profiles.json", 2, "app/data/equipment_profiles.json"],
    ["static/", 1, null], ["index.html", 2, "app/static/index.html"],
  ];

  const NODES = [
    ["browser", "Navegador", "formulário"], ["route", "Rota", "FastAPI"], ["valid", "Validação", "Pydantic"],
    ["taco", "TACO", "macros"], ["agent", "Agente", "mock ou IA"], ["check", "Conferência", "meta"], ["screen", "Tela", "resultado"],
  ];

  const ROUTES = [
    ["POST", "/recipes/adapt", "adapt_recipe"], ["GET", "/recipes/{id}", "get_recipe"], ["POST", "/recipes/{id}/audio", "generate_audio"],
    ["GET", "/foods/search", "search_foods"], ["GET", "/equipment", "list_equipment"], ["GET", "/health", "health"],
  ];

  /* ---------------------------------------------------------------- estado */

  const S = {
    open: false, token: 0, renderId: 0, running: false, done: false, auto: true, speed: "normal",
    idx: -1, reached: -1, failed: null, jump: null, advance: false,
    payload: null, health: null, pHealth: null, pEquip: null, pFoods: null, pAdapt: null,
    matches: [], base: null, timers: [],
  };
  const DWELL = { slow: 7000, normal: 4500, fast: 2500 };
  const els = {};

  const live = (id) => id === S.renderId;
  const clearTimers = () => { S.timers.forEach(clearInterval); S.timers = []; };
  const llmName = () => (S.health && S.health.llm_provider) || "mock";

  /* ---------------------------------------------------------------- blocos de dados */

  const setData = (...nodes) => { els.data.replaceChildren(...nodes.flat().filter(Boolean)); els.data.scrollTop = 0; };
  const lead = (text) => h("p", { class: "lead", text });
  const kv = (k, v, i = 0) => delay(h("div", { class: "dm-kv" }, h("span", { text: k }), h("span", { text: v })), i, 90);
  const box = (cls, ...kids) => h("div", { class: "dm-box " + cls }, ...kids);
  const tag = (text, cls = "") => h("span", { class: "dm-tag " + cls, text });

  function meter(label, value, goal, unit, ok) {
    const filled = Math.max(0, Math.min(10, Math.round((value / goal) * 10)));
    const cells = Array.from({ length: 10 }, (_, i) => delay(h("span", { class: "dm-cell" + (i < filled ? " on" : "") }), i, 70));
    return h("div", { class: "dm-meter" + (ok ? "" : " bad") },
      h("span", { class: "nm", text: label }), h("span", { class: "dm-bar" }, cells),
      h("span", { text: `${fmt(value)} de ${fmt(goal)} ${unit}` }));
  }

  /* ---------------------------------------------------------------- passos */

  const STEPS = [
    {
      node: "browser", packet: "JSON", title: "O formulário vira JSON", code: () => CODE.payload, files: ["app/static/index.html"],
      say: "O que foi digitado na tela é empacotado num JSON: texto da receita, equipamento, porções, meta e ingredientes.",
      show: async () => setData(lead("Este é o corpo da requisição, montado agora a partir do formulário:"), jsonBlock(S.payload)),
    },
    {
      node: "browser", packet: "POST", title: "O navegador chama a API", code: () => CODE.fetch, files: ["app/static/index.html"],
      say: "O fetch envia um POST para /recipes/adapt com o JSON no corpo. A partir daqui, o trabalho é do servidor.",
      show: async () => {
        if (!S.pAdapt) { S.postAt = Date.now(); S.pAdapt = postAdapt(S.payload); }
        const body = JSON.stringify(S.payload);
        const lines = [
          ["m", "POST /recipes/adapt HTTP/1.1"], ["hd", "Host: " + location.host], ["hd", "Content-Type: application/json"],
          ["hd", "Content-Length: " + new TextEncoder().encode(body).length], ["", ""], ["", body.length > 260 ? body.slice(0, 260) + " …" : body],
        ];
        const pre = h("pre", { class: "dm-http" });
        lines.forEach(([c, t], i) => pre.append(delay(h("span", { class: "l " + c, text: t || " " }), i, 120)));
        setData(lead("Requisição real enviada ao servidor neste momento:"), pre);
      },
    },
    {
      node: "route", packet: "rota", title: "O FastAPI encontra a rota", code: () => CODE.route, files: ["app/main.py", "app/api/routes/recipes.py"],
      say: "O FastAPI compara o método e o caminho com as rotas registradas e executa a função adapt_recipe. O Depends entrega o motor pronto.",
      show: async () => {
        const list = h("div", { class: "dm-routes" });
        ROUTES.forEach(([m, p, f], i) => list.append(delay(h("div", { class: i === 0 ? "on" : "" }, h("span", { text: m }), h("span", { text: `${p}  →  ${f}()` })), i, 120)));
        setData(lead("Rotas registradas na API. A requisição casou com a primeira:"), list,
          box("", h("span", { html: "O parâmetro <code>req: AdaptRequest</code> faz o FastAPI converter o JSON num objeto validado antes de a função começar." })));
      },
    },
    {
      node: "route", packet: "motor", title: "Quem é o agente? Mock ou IA",
      code: () => CODE.deps, files: ["app/dependencies.py", "app/config.py"],
      say: "O get_engine lê o .env e decide: o agente é o mock (resposta pronta) ou o Gemini (IA de verdade). Roda uma vez só (lru_cache).",
      show: async (id) => {
        const hl = await S.pHealth;
        if (!live(id)) return;
        if (!hl) return setData(box("err", "Não consegui ler /health."));
        const ai = hl.llm_provider === "gemini";
        setData(
          lead("Resposta real de GET /health:"),
          h("div", { class: "dm-cards" },
            delay(h("div", { class: "dm-card" + (ai ? " ai" : "") }, h("small", { text: "Agente (LLM)" }), h("b", { text: hl.llm_provider }),
              h("small", { text: ai ? "IA real, com retry e modelo reserva." : "Resposta pronta, sem internet e sem custo." })), 0),
            delay(h("div", { class: "dm-card" + (hl.tts_provider === "gemini" ? " ai" : "") }, h("small", { text: "Voz (TTS)" }), h("b", { text: hl.tts_provider }),
              h("small", { text: hl.tts_provider === "gemini" ? "Voz sintetizada pelo Gemini." : "Bipe de teste." })), 1, 200),
            delay(h("div", { class: "dm-card" }, h("small", { text: "Alimentos na TACO" }), h("b", { text: String(hl.foods_loaded) }),
              h("small", { text: "carregados do CSV na memória." })), 2, 200)),
          box("", h("span", { html: "Para trocar de agente, mude <code>LLM_PROVIDER=mock</code> ou <code>gemini</code> no <code>.env</code> e reinicie o servidor." })));
      },
    },
    {
      node: "valid", packet: "AdaptRequest", title: "O Pydantic valida os dados", code: () => CODE.validate, files: ["app/schemas/recipe.py"],
      say: "Antes de qualquer cálculo, cada campo é conferido: tipo, mínimo e máximo. Dado ruim volta como erro 422, sem gastar IA.",
      show: async (id) => {
        const p = S.payload, ing = p.ingredients || [];
        const inR = (v, a, b) => Number.isFinite(v) && v >= a && v <= b;
        const cal = p.goal.calories_kcal_per_serving;
        const rules = [
          ["recipe_text", "de 3 a 2000 caracteres", (p.recipe_text || "").length >= 3 && p.recipe_text.length <= 2000, `${(p.recipe_text || "").length} caracteres`],
          ["equipment", "airfryer ou pressure_cooker", ["airfryer", "pressure_cooker"].includes(p.equipment), p.equipment],
          ["servings", "inteiro de 1 a 12", Number.isInteger(p.servings) && inR(p.servings, 1, 12), p.servings],
          ["goal.protein_g_per_serving", "de 10 a 100 g", inR(p.goal.protein_g_per_serving, 10, 100), p.goal.protein_g_per_serving],
          ["goal.calories_kcal_per_serving", "vazio ou de 150 a 1500", cal == null || inR(cal, 150, 1500), cal == null ? "vazio" : cal],
          ["ingredients", "de 1 a 30 itens", inR(ing.length, 1, 30), `${ing.length} itens`],
          ["ingredients[].name", "de 2 a 80 caracteres", ing.every((i) => i.name.length >= 2 && i.name.length <= 80), "cada nome"],
          ["ingredients[].grams", "maior que 0, até 5000", ing.every((i) => i.grams > 0 && i.grams <= 5000), "cada peso"],
        ];
        const early = await Promise.race([S.pAdapt, sleep(1500)]);
        if (!live(id)) return;
        const server422 = early && early.status === 422;
        const list = h("div");
        rules.forEach(([field, rule, ok, val], i) =>
          list.append(delay(h("div", { class: "dm-rule" }, tag(ok ? "OK" : "ERRO", ok ? "" : "bad"),
            h("div", {}, h("div", { text: field }), h("div", { class: "why", text: `${rule}. Recebido: ${val}` }))), i, 140)));
        const out = [lead("Regras do modelo AdaptRequest aplicadas ao corpo recebido:"), list];
        if (server422) {
          out.push(box("err", h("b", { text: "O servidor respondeu 422 Unprocessable Entity" }),
            h("ul", {}, apiError(early).map((m) => h("li", { text: m })))),
            box("warn", "A requisição para aqui: o agente e a TACO nem chegam a rodar."));
          setData(out);
          return { fail: true };
        }
        out.push(box("", "Tudo dentro das regras. O servidor confirma na resposta final com status 200."));
        setData(out);
      },
    },
    {
      node: "taco", packet: "busca", title: "Busca dos alimentos na TACO", code: () => CODE.search, files: ["app/services/nutrition.py", "app/data/taco.csv"],
      say: "Cada ingrediente é comparado com os 597 alimentos da tabela por semelhança de texto. Nota abaixo de 0,6 não conta.",
      show: async (id) => {
        const results = await S.pFoods;
        if (!live(id)) return;
        S.matches = results.map((r) => (r && r[0] && r[0].score >= 0.6 ? r[0] : null));
        const list = h("div");
        S.payload.ingredients.forEach((ing, i) => {
          const r = (results[i] || []), top = r[0], ok = S.matches[i];
          list.append(delay(h("div", { class: "dm-match" },
            h("div", { class: "top" }, h("span", { class: "q", text: `"${ing.name}"` }), h("span", { text: top ? top.name : "nenhum resultado" })),
            h("div", { class: "dm-score" + (ok ? "" : " bad") }, h("i", { style: `width:${Math.round((top ? top.score : 0) * 100)}%` })),
            h("div", { class: "alt", text: (top ? `nota ${fmt(top.score, 2)}` : "nota 0") + (ok ? "" : " · abaixo de 0,6: fica fora dos totais") + (r[1] ? ` · 2º: ${r[1].name} (${fmt(r[1].score, 2)})` : "") })),
          i, 350));
        });
        setData(lead("Resultado real de GET /foods/search para cada ingrediente. A linha dourada marca o corte de 0,6:"), list);
      },
    },
    {
      node: "taco", packet: "macros", title: "Cálculo dos macros (sem IA)", code: () => CODE.macros, files: ["app/services/nutrition.py"],
      say: "gramas ÷ 100 × valor por 100 g. É conta de código, sempre com o mesmo resultado: a IA nunca calcula número.",
      show: async (id) => {
        const results = await S.pFoods;
        if (!live(id)) return;
        const tot = { k: 0, p: 0, f: 0, c: 0 }, sv = S.payload.servings || 1;
        const tbody = h("tbody");
        S.payload.ingredients.forEach((ing, i) => {
          const m = S.matches[i], d = m && m.per_100g, f = ing.grams / 100;
          if (d) { tot.k += d.calories_kcal * f; tot.p += d.protein_g * f; tot.f += d.fat_g * f; tot.c += d.carbs_g * f; }
          tbody.append(delay(h("tr", {},
            h("td", { text: ing.name }),
            h("td", { class: "num", text: fmt(ing.grams, 0) + " g" }),
            h("td", {}, h("span", { class: "calc", text: d ? `${fmt(ing.grams, 0)} ÷ 100 × ${fmt(d.protein_g)}` : "sem correspondência" })),
            h("td", { class: "num", text: d ? fmt(d.protein_g * f) + " g" : "-" }),
            h("td", { class: "num", text: d ? fmt(d.calories_kcal * f, 0) : "-" })), i, 250));
        });
        const n = S.payload.ingredients.length;
        tbody.append(delay(h("tr", { class: "sum" }, h("td", { text: "Total" }), h("td"), h("td"), h("td", { class: "num", text: fmt(tot.p) + " g" }), h("td", { class: "num", text: fmt(tot.k, 0) })), n, 250));
        tbody.append(delay(h("tr", { class: "sum" }, h("td", { text: `Por porção (÷ ${sv})` }), h("td"), h("td"), h("td", { class: "num", text: fmt(tot.p / sv) + " g" }), h("td", { class: "num", text: fmt(tot.k / sv, 0) })), n + 1, 250));
        S.base = { protein: tot.p / sv, kcal: tot.k / sv, fat: tot.f / sv, carbs: tot.c / sv };
        setData(lead("A conta feita com os valores reais da TACO (por 100 g) de cada alimento encontrado:"),
          h("table", { class: "dm-table" }, h("thead", {}, h("tr", {}, h("th", { text: "Ingrediente" }), h("th", { class: "num", text: "Peso" }), h("th", { text: "Conta (proteína)" }), h("th", { class: "num", text: "Proteína" }), h("th", { class: "num", text: "kcal" }))), tbody),
          box(S.base.protein >= S.payload.goal.protein_g_per_serving * 0.95 ? "" : "warn",
            `Base antes do agente: ${fmt(S.base.protein)} g de proteína por porção. Meta: ${fmt(S.payload.goal.protein_g_per_serving)} g.`));
      },
    },
    {
      node: "agent", packet: "prompt", title: "Montagem do prompt", code: () => CODE.prompt, files: ["app/services/llm.py", "app/services/equipment.py", "app/data/equipment_profiles.json"],
      say: "O sistema junta receita, meta, ingredientes, os macros já calculados e as faixas do equipamento, e monta o pedido ao agente.",
      show: async (id) => {
        const equip = await S.pEquip;
        if (!live(id)) return;
        const p = S.payload, b = S.base || { protein: 0, kcal: 0, fat: 0, carbs: 0 };
        const info = (equip || []).find((e) => e.id === p.equipment);
        const g = (info ? info.guidelines : []).slice(0, 4).map((x) => {
          const setting = x.temperature_c ? `${x.temperature_c[0]}-${x.temperature_c[1]} °C` : `pressão ${x.pressure || "alta"}`;
          return `- ${x.food}: ${setting}, ${x.minutes[0]}-${x.minutes[1]} min. ${x.tips}`;
        });
        const cal = p.goal.calories_kcal_per_serving;
        const rows = [
          ["sys", "[instrução de sistema] Você é um engenheiro de receitas hiperproteicas. Responda somente com o JSON pedido."],
          ["", ""],
          ["", `Receita ou ideia: ${p.recipe_text}`], ["", `Porções: ${p.servings}`], ["", ""],
          ["", `Meta por porção: ${fmt(p.goal.protein_g_per_serving)} g de proteína; ${cal ? fmt(cal) + " kcal" : "sem meta de calorias"}.`], ["", ""],
          ["", "Ingredientes disponíveis (peso total para todas as porções):"],
          ...p.ingredients.map((i) => ["", `- ${i.name}: ${fmt(i.grams)} g`]), ["", ""],
          ["", "Macros por porção calculados com a tabela TACO:"],
          ["hot", `proteína ${fmt(b.protein)} g, calorias ${fmt(b.kcal)} kcal, gordura ${fmt(b.fat)} g, carboidratos ${fmt(b.carbs)} g.`], ["", ""],
          ["", "Referências do equipamento:"], ["", info ? `Equipamento: ${info.label}` : "(equipamento)"], ...g.map((t) => ["", t]), ["", "…"],
        ];
        const pre = h("pre", { class: "dm-prompt" });
        rows.forEach(([c, t], i) => pre.append(delay(h("span", { class: "l " + c, text: t || " " }), i, 80, 2200)));
        setData(lead("Trecho do que o agente recebe (o texto é montado do mesmo jeito que no servidor):"), pre,
          box("", "Os números em dourado vieram da TACO. O agente recebe a conta pronta e só escreve a receita."));
      },
    },
    {
      node: "agent", packet: "receita", title: "O agente escreve a receita",
      code: () => (llmName() === "gemini" ? CODE.gemini : CODE.mock), files: ["app/services/llm.py"],
      say: () => (llmName() === "gemini"
        ? "O Gemini recebe o prompt e devolve um JSON no formato RecipeDraft. Se der 503, tenta de novo e usa um modelo reserva."
        : "O MockLLMClient devolve uma receita pronta, na hora, sem internet. Serve para desenvolver e testar a API sem gastar IA."),
      show: async (id) => {
        const pending = !S.settled;
        if (pending) {
          const t0 = S.postAt || Date.now(), label = h("span", { text: "Aguardando o agente…" });
          setData(h("div", { class: "dm-wait" }, h("span", { class: "dm-spin" }), label));
          S.timers.push(setInterval(() => { label.textContent = `Aguardando o agente… ${fmt((Date.now() - t0) / 1000)} s desde o envio`; }, 100));
        }
        const r = await S.pAdapt;
        S.settled = true;
        if (!live(id)) return;
        clearTimers();
        if (!r.ok) {
          setData(box("err", h("b", { text: `A API respondeu ${r.status}` }), h("ul", {}, apiError(r).map((m) => h("li", { text: m })))),
            box("warn", "O erro do agente vira HTTP 502 na rota (LLMError). A tela mostra a mensagem."));
          return { fail: true };
        }
        const d = r.data;
        setData(
          kv("Agente que respondeu", d.generated_by, 0), kv("Tempo da chamada completa", `${fmt(r.ms, 0)} ms`, 1),
          kv("Título", d.title, 2),
          d.substitutions.length ? h("div", {}, h("b", { text: "Substituições propostas" }),
            h("ul", {}, d.substitutions.map((s, i) => delay(h("li", { text: `${s.original} por ${s.replacement}. ${s.reason}` }), i + 3, 200)))) : null,
          h("div", {}, h("b", { text: "Lista final de ingredientes" }),
            h("ul", {}, d.ingredients.map((i, k) => delay(h("li", { text: `${fmt(i.grams, 0)} g de ${i.name}` }), k + 3, 120)))),
          kv("Passos escritos", String(d.steps.length), 8),
          box("", d.generated_by === "gemini"
            ? "A resposta foi validada contra o RecipeDraft (JSON schema). Se não casar, vira erro em vez de dado quebrado."
            : "Resposta determinística: a mesma entrada gera sempre a mesma saída."));
      },
    },
    {
      node: "check", packet: "meta?", title: "Recalcula e confere a meta", code: () => CODE.check, files: ["app/services/recipe_engine.py"],
      say: "A lista que o agente devolveu passa de novo pela TACO. Se a proteína ficou abaixo da meta ou um tempo saiu da faixa do equipamento, o motor pede 1 correção ao agente.",
      show: async (id) => {
        const r = await S.pAdapt;
        if (!live(id)) return;
        if (!r.ok) return setData(box("err", "Sem resposta válida da API nesta etapa."));
        const d = r.data, per = d.nutrition.per_serving, g = S.payload.goal, c = d.goal_check;
        const out = [
          lead("Antes e depois, os dois números calculados pela TACO (não pelo agente):"),
          S.base ? meter("Proteína antes", S.base.protein, g.protein_g_per_serving, "g", S.base.protein >= g.protein_g_per_serving * 0.95) : null,
          meter("Proteína depois", per.protein_g, g.protein_g_per_serving, "g", c.protein_ok),
        ];
        if (g.calories_kcal_per_serving) out.push(meter("Calorias depois", per.calories_kcal, g.calories_kcal_per_serving, "kcal", c.calories_ok !== false));
        out.push(kv("protein_ok", String(c.protein_ok), 4), kv("Diferença na proteína", `${c.protein_delta_g > 0 ? "+" : ""}${fmt(c.protein_delta_g)} g`, 5));
        if (c.calories_ok != null) out.push(kv("calories_ok", String(c.calories_ok), 6));
        out.push(c.protein_ok
          ? box("", "Meta de proteína atingida. Se a 1ª tentativa tivesse errado, o motor já teria reenviado ao agente com o texto de correção.")
          : box("warn", "Meta não atingida mesmo após a tentativa de correção. O motor fica com a tentativa mais próxima e avisa na resposta."));
        d.warnings.forEach((w) => out.push(box("warn", w)));
        setData(out);
      },
    },
    {
      node: "screen", packet: "200 OK", title: "A resposta volta como JSON", code: () => CODE.response, files: ["app/services/recipe_engine.py", "app/schemas/recipe.py"],
      say: "O motor monta o RecipeResponse (id, receita, nutrição, avisos) e o FastAPI devolve em JSON com status 200.",
      show: async (id) => {
        const r = await S.pAdapt;
        if (!live(id)) return;
        if (!r.ok) return setData(box("err", "Sem resposta válida da API nesta etapa."));
        const d = r.data;
        setData(kv(`HTTP ${r.status}`, `${fmt(r.ms, 0)} ms`, 0), lead("Resposta real (resumida):"),
          jsonBlock({
            id: d.id, title: d.title, equipment_label: d.equipment_label, servings: d.servings, generated_by: d.generated_by,
            goal_check: d.goal_check,
            nutrition: { source: d.nutrition.source, per_serving: d.nutrition.per_serving, unmatched: d.nutrition.unmatched },
            warnings: d.warnings, steps: `[${d.steps.length} passos]`,
          }));
      },
    },
    {
      node: "screen", packet: "tela", title: "A tela desenha o resultado", code: () => CODE.screen, files: ["app/static/index.html"],
      say: "O JavaScript recebe o JSON e desenha título, barras de proteína, tabela nutricional e passo a passo.",
      show: async (id) => {
        const r = await S.pAdapt;
        if (!live(id)) return;
        const canShow = r && r.ok && typeof renderRecipe === "function";
        setData(
          lead("A função renderRecipe() monta estes blocos com os dados da resposta:"),
          h("ul", {}, ["título e equipamento", "barras de proteína e calorias contra a meta", "avisos em amarelo, se houver", "tabela nutricional por porção",
            "ingredientes, substituições e passo a passo"].map((t, i) => delay(h("li", { text: t }), i, 220))),
          canShow ? h("button", { class: "dm-btn", type: "button", text: "Fechar e ver na tela", onclick: showOnPage }) : null);
      },
    },
    {
      node: "screen", packet: "áudio", title: "Modo mãos livres (áudio)", code: () => CODE.audio, files: ["app/services/recipe_engine.py", "app/services/tts.py"],
      say: "Opcional: o texto dos passos vira fala pelo cliente de TTS. No mock é um bipe de teste; com Gemini é uma voz de verdade.",
      show: async (id) => {
        const r = await S.pAdapt;
        if (!live(id)) return;
        if (!r || !r.ok) return setData(box("err", "Sem receita gerada para narrar."));
        const slot = h("div"), btn = h("button", { class: "dm-btn", type: "button", text: "Gerar áudio de verdade" });
        btn.addEventListener("click", async () => {
          btn.disabled = true; btn.textContent = "Gerando áudio…";
          try {
            const res = await fetch(`/recipes/${r.data.id}/audio`, { method: "POST" });
            const data = await res.json();
            if (!res.ok) throw new Error(apiError({ data, status: res.status }).join("; "));
            slot.replaceChildren(jsonBlock(data), h("audio", { controls: "", autoplay: "", src: `${data.audio_url}?t=${Date.now()}` }));
          } catch (e) { slot.replaceChildren(box("err", e.message)); }
          btn.disabled = false; btn.textContent = "Gerar de novo";
        });
        setData(kv("Voz (TTS)", (S.health && S.health.tts_provider) || "mock", 0),
          lead("Chama POST /recipes/{id}/audio: o texto é montado por narration_script() e vira um arquivo WAV."), btn, slot);
      },
    },
  ];

  /* ---------------------------------------------------------------- pintura */

  function paintTree(active) {
    els.tree.replaceChildren(...TREE.map(([label, depth, path]) =>
      h("div", { class: (path ? "" : "dir ") + (path && active.includes(path) ? "on" : ""), style: `padding-left:${depth * 12 + 4}px`, text: label })));
  }

  function paintCode(c) {
    if (!c) { els.code.replaceChildren(h("p", { class: "dm-empty", text: "Cada passo mostra aqui o arquivo e a função que está rodando." })); return; }
    const lines = c.text.split("\n"), box = h("div", { class: "dm-code" });
    lines.forEach((ln, i) => {
      const n = i + 1, hot = (c.hl || []).some(([a, b]) => n >= a && n <= b);
      box.append(delay(h("div", { class: "ln" + (hot ? " hl" : "") }, h("span", { class: "no", text: String(c.start + i) }), h("span", { class: "tx", html: hiCode(ln) || " " })), i, 28, 900));
    });
    els.code.replaceChildren(
      h("div", { class: "dm-where" }, h("span", { class: "file", text: c.file }), h("span", { class: "fn", text: c.fn })), box);
  }

  function paintDots() {
    [...els.dots.children].forEach((b, i) => {
      b.className = "dm-dot" + (S.failed === i ? " fail" : i === S.idx ? " on" : i < S.idx ? " done" : "");
      b.disabled = i > S.reached;
    });
  }

  function paintNodes() {
    const st = STEPS[S.idx], cur = st ? NODES.findIndex((n) => n[0] === st.node) : -1;
    [...els.nodes.children].forEach((el, i) => {
      el.className = "dm-node" + (i < cur ? " done" : i === cur ? (S.failed === S.idx ? " fail" : " on") : "");
    });
    if (cur >= 0) {
      const target = els.nodes.children[cur];
      els.packet.textContent = st.packet;
      els.packet.style.left = target.offsetLeft + target.offsetWidth / 2 + "px";
    }
  }

  function paintChrome() {
    const st = STEPS[S.idx];
    els.no.textContent = st ? `PASSO ${S.idx + 1} DE ${STEPS.length}` : "PRONTO PARA COMEÇAR";
    els.title.textContent = st ? st.title : "Como uma requisição percorre a API";
    const say = st ? (typeof st.say === "function" ? st.say() : st.say) : "A demonstração executa a API de verdade, com os dados do formulário, e mostra cada etapa: o arquivo, a função e o dado que passa por ali.";
    els.say.textContent = say;
    paintCode(st ? st.code() : null);
    paintTree(st ? st.files : []);
    paintNodes();
    paintDots();
  }

  function paintControls() {
    const play = els.play;
    play.textContent = !S.running ? (S.done || S.failed != null ? "↻ Executar de novo" : "▶ Executar") : S.auto ? "⏸ Pausar" : "▶ Continuar";
    els.prev.disabled = S.idx <= 0;
    els.next.disabled = S.idx < 0 || (!S.running && S.idx >= Math.min(S.reached, STEPS.length - 1));
    els.fail.disabled = S.running;
    paintDots();
  }

  /* ---------------------------------------------------------------- execução */

  async function goTo(i) {
    const id = ++S.renderId;
    clearTimers();
    S.idx = i;
    S.reached = Math.max(S.reached, i);
    paintChrome();
    paintControls();
    try {
      const r = await STEPS[i].show(id);
      if (!live(id)) return;
      if (r && r.fail) S.failed = i;
    } catch (e) {
      if (!live(id)) return;
      setData(box("err", String(e && e.message ? e.message : e)));
      S.failed = i;
    }
    paintNodes();
    paintControls();
  }

  async function waitStep(tok) {
    let waited = 0;
    while (tok === S.token) {
      if (S.advance) { S.advance = false; return; }
      if (S.auto) waited += 80;
      if (S.auto && waited >= DWELL[S.speed]) return;
      await sleep(80);
    }
  }

  function buildPayload() {
    let p;
    try { p = typeof payload === "function" ? payload() : null; } catch { p = null; }
    if (!p || !p.ingredients.length) p = JSON.parse(JSON.stringify(FALLBACK_PAYLOAD)); // sem ingredientes na tela: usa o exemplo
    if (els.fail.checked) p.goal.protein_g_per_serving = 500; // provoca o erro 422 de propósito
    return p;
  }

  async function run() {
    const tok = ++S.token;
    S.renderId++;
    clearTimers();
    Object.assign(S, { running: true, done: false, failed: null, jump: null, advance: false, auto: true, reached: -1, idx: -1, matches: [], base: null, settled: false });
    S.payload = buildPayload();
    S.pHealth = fetchJson("/health").then((x) => { S.health = x; paintBadges(); return x; });
    S.pEquip = fetchJson("/equipment");
    S.pFoods = Promise.all(S.payload.ingredients.map((i) => (i.name.length >= 2 ? fetchJson(`/foods/search?q=${encodeURIComponent(i.name)}&limit=3`) : null)));
    S.pAdapt = null;
    await S.pHealth;
    let i = 0;
    while (i < STEPS.length && tok === S.token) {
      await goTo(i);
      if (tok !== S.token) return;
      if (S.failed != null) break;
      if (i === STEPS.length - 1) break;
      await waitStep(tok);
      if (tok !== S.token) return;
      if (S.jump != null) { i = S.jump; S.jump = null; } else i++;
    }
    if (tok === S.token) { S.running = false; S.done = S.failed == null; paintControls(); }
  }

  function jumpTo(i) {
    if (i < 0 || i > S.reached) return;
    if (S.running) { S.jump = i; S.advance = true; } else goTo(i);
  }
  const prev = () => jumpTo(S.idx - 1);
  const next = () => {
    if (S.running) S.advance = true;
    else if (S.idx >= 0 && S.idx < S.reached) goTo(S.idx + 1);
  };
  const togglePlay = () => {
    if (!S.running) run();
    else { S.auto = !S.auto; paintControls(); }
  };

  /* Fecha o pop-up e desenha a receita gerada na tela, usando as funções do index.html. */
  async function showOnPage() {
    const r = await S.pAdapt;
    close();
    try {
      lastPayload = S.payload;
      renderRecipe(r.data);
    } catch { /* se o index.html mudar, a demo só fecha */ }
  }

  /* ---------------------------------------------------------------- janela */

  function paintBadges() {
    if (!els.badges) return;
    const hl = S.health;
    els.badges.replaceChildren(...(hl ? [
      h("span", { class: "dm-badge" + (hl.llm_provider === "gemini" ? " ai" : ""), text: `AGENTE: ${hl.llm_provider}` }),
      h("span", { class: "dm-badge" + (hl.tts_provider === "gemini" ? " ai" : ""), text: `VOZ: ${hl.tts_provider}` }),
    ] : []));
  }

  function intro() {
    setData(
      lead("Esta demonstração roda a API de verdade, com os dados que estão no formulário agora, e mostra o caminho da requisição do navegador até a resposta."),
      h("ul", {}, [
        "Em cima: o caminho dos dados, com o pacote andando entre as etapas.",
        "À esquerda: a pasta e o arquivo em execução.",
        "No meio: a função e o trecho de código daquele momento.",
        "Aqui: os dados reais que passam por ali.",
      ].map((t) => h("li", { text: t }))),
      box("", h("span", { html: "Para mostrar o <b>mock</b> e a <b>IA</b>, troque <code>LLM_PROVIDER</code> no <code>.env</code>, reinicie o servidor e execute de novo." })),
      h("button", { class: "dm-btn", type: "button", text: "▶ Executar", onclick: run }));
  }

  function build() {
    const root = h("div", { class: "dm-root", role: "dialog", "aria-modal": "true", "aria-label": "A API por dentro" });
    els.root = root;
    els.badges = h("div", { style: "display:flex;gap:8px;flex-wrap:wrap" });
    els.close = h("button", { class: "dm-btn quiet", type: "button", text: "Fechar (Esc)", onclick: close });
    els.packet = h("div", { class: "dm-packet", text: "JSON" });
    els.nodes = h("div", { class: "dm-nodes" }, NODES.map(([, name, sub]) => h("div", { class: "dm-node" }, name, h("small", { text: sub }))));
    els.no = h("span", { class: "dm-step-no" });
    els.title = h("h3");
    els.say = h("p");
    els.tree = h("div", { class: "dm-tree" });
    els.code = h("div");
    els.data = h("div", { class: "dm-data" });
    els.prev = h("button", { class: "dm-btn quiet", type: "button", text: "◀ Anterior", onclick: prev });
    els.play = h("button", { class: "dm-btn", type: "button", onclick: togglePlay });
    els.next = h("button", { class: "dm-btn quiet", type: "button", text: "Próximo ▶", onclick: next });
    els.speed = h("select", { "aria-label": "Velocidade", onchange: (e) => { S.speed = e.target.value; } },
      h("option", { value: "slow", text: "Lento" }), h("option", { value: "normal", text: "Normal", selected: "" }), h("option", { value: "fast", text: "Rápido" }));
    els.fail = h("input", { type: "checkbox" });
    els.dots = h("div", { class: "dm-dots" }, STEPS.map((s, i) => h("button", { class: "dm-dot", type: "button", title: s.title, "aria-label": `Passo ${i + 1}: ${s.title}`, text: String(i + 1), onclick: () => jumpTo(i) })));

    root.append(h("div", { class: "dm-win" },
      h("div", { class: "dm-head" }, h("h2", { text: "A API por dentro" }), els.badges, els.close),
      h("div", { class: "dm-flow" }, h("div", { class: "dm-lane" }, els.packet), els.nodes),
      h("div", { class: "dm-say" }, els.no, els.title, els.say),
      h("div", { class: "dm-main" },
        h("div", { class: "dm-pane dm-tree-pane" }, h("h4", { text: "PASTAS" }), els.tree),
        h("div", { class: "dm-pane" }, h("h4", { text: "ONDE ESTÁ O CÓDIGO" }), els.code),
        h("div", { class: "dm-pane" }, h("h4", { text: "DADOS NESTE MOMENTO" }), els.data)),
      h("div", { class: "dm-foot" }, els.prev, els.play, els.next,
        h("label", { class: "dm-opt" }, "Velocidade", els.speed),
        h("label", { class: "dm-opt" }, els.fail, "Provocar erro 422"),
        h("span", { class: "dm-keys", text: "Setas: passos · Espaço: pausar" }), els.dots)));
    root.addEventListener("mousedown", (e) => { if (e.target === root) close(); });
    document.body.append(root);
  }

  function reset() {
    Object.assign(S, { running: false, done: false, failed: null, idx: -1, reached: -1, jump: null, advance: false });
    S.token++; S.renderId++; clearTimers();
    paintChrome(); paintControls(); intro();
    els.packet.style.left = els.nodes.children[0].offsetLeft + els.nodes.children[0].offsetWidth / 2 + "px";
  }

  let opener = null;
  function open() {
    if (!els.root) build();
    opener = document.activeElement;
    S.open = true;
    els.root.classList.add("open");
    document.body.style.overflow = "hidden";
    reset();
    fetchJson("/health").then((x) => { S.health = x; paintBadges(); });
    els.play.focus();
  }

  function close() {
    if (!S.open) return;
    S.open = false;
    S.token++; S.renderId++; S.running = false; clearTimers();
    els.root.classList.remove("open");
    document.body.style.overflow = "";
    if (opener && opener.focus) opener.focus();
  }

  document.addEventListener("keydown", (e) => {
    if (!S.open) return;
    const tag = (e.target.tagName || "").toLowerCase();
    if (e.key === "Escape") { e.preventDefault(); close(); }
    else if (e.key === "ArrowRight") { e.preventDefault(); next(); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); prev(); }
    else if (e.key === " " && !["button", "select", "input", "audio"].includes(tag)) { e.preventDefault(); if (S.running) togglePlay(); }
  });

  /* ---------------------------------------------------------------- partida */

  function start() {
    const css = h("link", { rel: "stylesheet", href: CSS_URL });
    document.head.append(css);
    document.body.append(h("button", { class: "dm-launch", type: "button", text: "▶ API por dentro", onclick: open }));
    if (/[?&]demo\b/.test(location.search)) open();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();

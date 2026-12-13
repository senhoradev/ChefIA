import threading
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import catalog, conversation, recipes
from app.config import BASE_DIR, get_settings
from app.dependencies import get_engine
from app.services.recipe_engine import OutOfScope, RecipeEngine

DESCRIPTION = """
Adapta receitas para metas de proteína e calorias, com tempos calibrados para
**airfryer** e **panela de pressão elétrica**.

Os macros vêm da **tabela TACO** (cálculo determinístico). O modelo só escreve a
receita, e o passo a passo pode ser ouvido em áudio no modo mãos livres.
"""

TAGS = [
    {"name": "Receitas", "description": "Adaptar uma receita e ouvir o passo a passo."},
    {"name": "Conversa", "description": "Ajustar a receita com novos pedidos e ver o histórico."},
    {"name": "Avaliação", "description": "Métricas de qualidade calculadas pelo código."},
    {"name": "Alimentos", "description": "Consulta à tabela TACO."},
    {"name": "Equipamentos", "description": "Faixas de cocção de referência."},
    {"name": "Sistema", "description": "Estado da aplicação."},
]

def warm_up() -> None:
    get_engine().warm_up()


@asynccontextmanager
async def lifespan(_: FastAPI):
    if get_settings().warm_up_models:  # o servidor já responde enquanto os modelos carregam
        threading.Thread(target=warm_up, daemon=True).start()
    yield


app = FastAPI(
    lifespan=lifespan,
    title="ChefIA",
    description=DESCRIPTION,
    version="0.1.0",
    openapi_tags=TAGS,
    docs_url=None,
)

app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
app.include_router(recipes.router)
app.include_router(conversation.router)
app.include_router(catalog.router)


@app.middleware("http")
async def server_timing(request: Request, call_next):
    """Tempo de cada requisição no cabeçalho padrão Server-Timing (visível no DevTools)."""
    start = time.perf_counter()
    response = await call_next(request)
    response.headers["Server-Timing"] = f"app;dur={(time.perf_counter() - start) * 1000:.1f}"
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        # "no-cache" não impede o cache: obriga o navegador a perguntar se o arquivo mudou antes de usá-lo.
        # Sem isso, uma página nova pode aparecer com o CSS ou o JS da versão anterior.
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.exception_handler(OutOfScope)
def out_of_scope_handler(_: Request, exc: OutOfScope) -> JSONResponse:
    return JSONResponse(
        status_code=422, content={"detail": str(exc), "unmatched": exc.unmatched, "layer": exc.layer}
    )


@app.get("/", include_in_schema=False)
def home() -> FileResponse:
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/docs", include_in_schema=False)
def swagger_docs() -> HTMLResponse:
    page = get_swagger_ui_html(
        openapi_url=app.openapi_url,
        title=f"{app.title} - API",
        swagger_ui_parameters={
            "docExpansion": "list",
            "defaultModelsExpandDepth": -1,
            "displayRequestDuration": True,
        },
    )
    theme = '<link rel="stylesheet" href="/static/css/swagger-theme.css"></head>'
    return HTMLResponse(page.body.decode().replace("</head>", theme))


@app.get("/health", tags=["Sistema"], summary="Estado da aplicação")
def health(engine: RecipeEngine = Depends(get_engine)):
    return {
        "status": "ok",
        "llm_provider": engine.llm.name,
        "tts_provider": engine.tts.name,
        "foods_loaded": len(engine.foods),
    }

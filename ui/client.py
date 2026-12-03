"""Cliente HTTP da API do ChefIA, usado pela interface Streamlit.

Fica separado da tela para poder ser testado sem navegador: nos testes, `HTTP_FACTORY`
aponta para o TestClient do FastAPI e tudo roda em memória.
"""

from collections.abc import Callable, Iterable

import httpx

DEFAULT_API_URL = "http://127.0.0.1:8000"
TIMEOUT_SECONDS = 180  # o Gemini pode demorar; o mock responde na hora

HTTP_FACTORY: Callable[[str], httpx.Client] | None = None


class ApiError(RuntimeError):
    """Erro da API ou de conexão, com uma mensagem pronta para mostrar ao usuário."""


def format_error(detail) -> str:
    if isinstance(detail, list):
        parts = []
        for item in detail:
            where = " > ".join(str(p) for p in item.get("loc", [])[1:])
            parts.append(f"{where}: {item.get('msg', '')}" if where else item.get("msg", ""))
        return "\n".join(parts)
    return str(detail)


def build_payload(
    recipe_text: str,
    equipment: str,
    servings: int,
    protein: float,
    calories: float | None,
    rows: Iterable[tuple[str, float]],
) -> dict:
    return {
        "recipe_text": recipe_text.strip(),
        "equipment": equipment,
        "servings": int(servings),
        "goal": {
            "protein_g_per_serving": protein,
            "calories_kcal_per_serving": calories,
        },
        "ingredients": [
            {"name": str(name).strip(), "grams": float(grams)}
            for name, grams in rows
            if str(name).strip() and grams and float(grams) > 0
        ],
    }


class ApiClient:
    def __init__(self, base_url: str = DEFAULT_API_URL, http: httpx.Client | None = None):
        self.base_url = base_url.rstrip("/")
        self._http = http or httpx.Client(base_url=self.base_url, timeout=TIMEOUT_SECONDS)

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise ApiError(f"Não consegui falar com a API em {self.base_url}. Ela está rodando?") from exc
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            raise ApiError(format_error(detail))
        return response

    def health(self) -> dict:
        return self._request("GET", "/health").json()

    def adapt(self, payload: dict) -> dict:
        return self._request("POST", "/recipes/adapt", json=payload).json()

    def refine(self, recipe_id: str, instruction: str, goal: dict | None = None) -> dict:
        body: dict = {"instruction": instruction}
        if goal:
            body["goal"] = goal
        return self._request("POST", f"/recipes/{recipe_id}/refine", json=body).json()

    def history(self, recipe_id: str) -> dict:
        return self._request("GET", f"/recipes/{recipe_id}/history").json()

    def evaluation(self, recipe_id: str) -> dict:
        return self._request("GET", f"/recipes/{recipe_id}/evaluation").json()

    def audio(self, recipe_id: str) -> bytes:
        info = self._request("POST", f"/recipes/{recipe_id}/audio").json()
        return self._request("GET", info["audio_url"]).content


def make_client(base_url: str) -> ApiClient:
    if HTTP_FACTORY is not None:
        return ApiClient(base_url, http=HTTP_FACTORY(base_url))
    return ApiClient(base_url)

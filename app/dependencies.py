from functools import lru_cache

from app.config import get_settings
from app.services.equipment import EquipmentCatalog
from app.services.llm import GeminiLLMClient, LLMClient, MockLLMClient
from app.services.nutrition import FoodTable
from app.services.recipe_engine import RecipeEngine
from app.services.tts import GeminiTTSClient, MockTTSClient, TTSClient


def _require_key(key: str, provider_var: str) -> str:
    if not key:
        raise RuntimeError(
            f"{provider_var}=gemini exige GEMINI_API_KEY no arquivo .env."
        )
    return key


@lru_cache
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
        )

    return RecipeEngine(
        foods=FoodTable.from_csv(s.taco_path),
        equipment=EquipmentCatalog.from_json(s.equipment_path),
        llm=llm,
        tts=tts,
        audio_dir=s.audio_dir,
        correction_budget_s=s.correction_budget_seconds,
        cache_size=s.llm_cache_size,
    )

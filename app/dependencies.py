from functools import lru_cache

from app.config import get_settings
from app.services.equipment import EquipmentCatalog
from app.services.guard import DomainGuard
from app.services.knowledge import ChromaKnowledgeBase, sentence_embedding
from app.services.llm import GeminiLLMClient, LLMClient, MockLLMClient
from app.services.nli import TransformersNLI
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

    foods = FoodTable.from_csv(s.taco_path)
    knowledge = guard = None
    if s.knowledge_provider == "chroma":
        knowledge = ChromaKnowledgeBase(
            foods.all(), lambda: sentence_embedding(s.embedding_model), s.embedding_model, s.chroma_dir
        )
        guard = DomainGuard(knowledge, llm if s.domain_llm_check else None, s.domain_max_distance)
    nli = TransformersNLI(s.nli_model) if s.nli_provider == "transformers" else None

    return RecipeEngine(
        foods=foods,
        equipment=EquipmentCatalog.from_json(s.equipment_path),
        llm=llm,
        tts=tts,
        audio_dir=s.audio_dir,
        correction_budget_s=s.correction_budget_seconds,
        cache_size=s.llm_cache_size,
        guard=guard,
        knowledge=knowledge,
        nli=nli,
        context_max_distance=s.context_max_distance,
    )

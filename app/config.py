from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    llm_provider: Literal["mock", "gemini"] = "mock"
    tts_provider: Literal["mock", "gemini"] = "mock"

    gemini_api_key: str = ""
    gemini_text_model: str = "gemini-3.8-flash"
    gemini_tts_model: str = "gemini-3.8-flash-tts"
    gemini_tts_voice: str = "Kore"

    taco_path: Path = BASE_DIR / "data" / "taco.csv"
    equipment_path: Path = BASE_DIR / "data" / "equipment_profiles.json"
    audio_dir: Path = BASE_DIR / "static" / "audio"


@lru_cache
def get_settings() -> Settings:
    return Settings()

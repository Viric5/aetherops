import os
from dataclasses import dataclass

@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./aetherops.db")
    llm_enabled: bool = os.getenv("LLM_ENABLED", "false").lower() == "true"
    llm_base_url: str = os.getenv("LLM_BASE_URL", "http://localhost:11434/v1")
    llm_api_key: str = os.getenv("LLM_API_KEY", "ollama")
    llm_model: str = os.getenv("LLM_MODEL", "llama3.1:8b")
    app_name: str = os.getenv("APP_NAME", "AetherOps")

settings = Settings()

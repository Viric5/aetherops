import os
from dataclasses import dataclass

from sqlalchemy.engine import make_url


DEFAULT_SESSION_SECRET = "local-development-secret-change-before-deploying"


def normalize_database_url(value: str) -> str:
    if not value.startswith(("postgres://", "postgresql://", "postgresql+")):
        return value

    url = make_url(value)
    if url.drivername in {
        "postgres",
        "postgresql",
        "postgresql+psycopg",
        "postgresql+psycopg2",
    }:
        url = url.set(drivername="postgresql+asyncpg")

    query = dict(url.query)
    ssl_mode = query.pop("sslmode", None)
    query.pop("channel_binding", None)
    if ssl_mode is not None:
        query.setdefault("ssl", ssl_mode)
    return url.set(query=query).render_as_string(hide_password=False)


@dataclass(frozen=True)
class Settings:
    database_url: str = normalize_database_url(
        os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./aetherops.db")
    )
    llm_enabled: bool = os.getenv("LLM_ENABLED", "false").lower() == "true"
    llm_base_url: str = os.getenv("LLM_BASE_URL", "https://openrouter.ai/api/v1")
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    llm_model: str = os.getenv("LLM_MODEL", "google/gemma-4-26b-a4b-it:free")
    app_name: str = os.getenv("APP_NAME", "AetherOps")
    app_environment: str = os.getenv("APP_ENV", "development")
    session_secret: str = os.getenv(
        "SESSION_SECRET", DEFAULT_SESSION_SECRET
    )
    session_ttl_seconds: int = 60 * 60 * 24 * 90

    def validate(self):
        if self.app_environment != "production":
            return
        if (
            self.session_secret == DEFAULT_SESSION_SECRET
            or len(self.session_secret) < 32
        ):
            raise RuntimeError("Set SESSION_SECRET to a random value of at least 32 characters")
        if self.database_url.startswith("sqlite"):
            raise RuntimeError("Production deployments require a persistent PostgreSQL DATABASE_URL")


settings = Settings()

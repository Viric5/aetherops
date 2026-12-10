from app.config import normalize_database_url


def test_postgres_provider_url_uses_asyncpg_and_supported_tls_options():
    url = normalize_database_url(
        "postgresql://user:pass@db.example/neondb"
        "?sslmode=require&channel_binding=require"
    )

    assert url == "postgresql+asyncpg://user:pass@db.example/neondb?ssl=require"


def test_sqlite_url_is_unchanged():
    url = "sqlite+aiosqlite:///./aetherops.db"

    assert normalize_database_url(url) == url

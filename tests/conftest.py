import os
from pathlib import Path

TEST_DATABASE = Path("test-aetherops.db")
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./test-aetherops.db"
os.environ["LLM_ENABLED"] = "false"

import pytest_asyncio

from app.infrastructure.db import engine, init_db


@pytest_asyncio.fixture(autouse=True)
async def initialize_database():
    if TEST_DATABASE.exists():
        TEST_DATABASE.unlink()
    await init_db()
    yield
    await engine.dispose()
    if TEST_DATABASE.exists():
        TEST_DATABASE.unlink()

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from core.database import close_db, init_db


@pytest.fixture
async def bot_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Path]:
    path = tmp_path / "bot.db"
    monkeypatch.setenv("BOT_DB_PATH", str(path))
    await init_db()
    try:
        yield path
    finally:
        await close_db()

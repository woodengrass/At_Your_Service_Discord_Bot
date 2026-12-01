import os
import subprocess
import sys
from pathlib import Path

from core import database


def test_resolve_db_path_is_independent_of_working_directory(
    monkeypatch: object,
    tmp_path: Path,
) -> None:
    """資料庫預設與相對覆寫路徑都必須以專案根目錄解析。"""
    monkeypatch.chdir(tmp_path)

    assert database.resolve_db_path(None) == database.DEFAULT_DB_PATH.resolve()
    assert database.resolve_db_path("custom/bot.db") == (database.PROJECT_ROOT / "custom/bot.db").resolve()


def test_startup_uses_database_path_from_token_env(tmp_path: Path) -> None:
    configured_path = tmp_path / "configured.db"
    import_path = tmp_path / "import-time.db"
    (tmp_path / "token.env").write_text(
        f'DISCORD_BOT_TOKEN=test-token\nBOT_DB_PATH="{configured_path}"\n', encoding="utf-8"
    )
    environment = {**os.environ, "PYTHONPATH": str(database.PROJECT_ROOT), "BOT_DB_PATH": str(import_path)}
    environment.pop("DISCORD_BOT_TOKEN", None)
    environment.pop("PYTHON_DOTENV_DISABLED", None)
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import asyncio
import os
from unittest.mock import patch

from core.database import close_db, init_db

del os.environ["BOT_DB_PATH"]
from bot import bot, main

async def start_without_discord(token):
    assert token == "test-token"
    await init_db()
    await close_db()

with patch.object(bot, "start", start_without_discord):
    asyncio.run(main())
""",
        ],
        cwd=tmp_path,
        env=environment,
        check=True,
    )
    assert configured_path.is_file(), f"Database was created at import-time path: {import_path.is_file()}"
    assert not import_path.exists()

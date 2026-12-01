import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path

import aiosqlite
import pytest

from core import audit_log_repository, database, guild_settings_repository
from core.guild_setting_definitions import (
    ANTI_SPAM_ALLOWED_CHANNEL_IDS,
    ANTI_SPAM_MULTI_CHANNEL,
    LOG_CHANNEL_ID,
    VERIFICATION_NEW_ACCOUNT_DAYS,
    VERIFICATION_VERIFIED_ROLE_ID,
    WELCOME_AVATAR,
    WELCOME_DESCRIPTION,
)
from core.guild_settings import SettingsManager
from features.warnings import repository as warning_repository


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


@pytest.fixture
async def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Path]:
    path = tmp_path / "bot.db"
    monkeypatch.setenv("BOT_DB_PATH", str(path))
    await database.init_db()
    try:
        yield path
    finally:
        await database.close_db()


async def test_audit_commit_does_not_persist_failed_settings_write(db_path: Path) -> None:
    async with aiosqlite.connect(db_path) as observer:
        # RAISE(FAIL) preserves the changes made by the statement before the error.
        await observer.execute(
            """
            CREATE TRIGGER fail_setting AFTER INSERT ON guild_settings
            BEGIN
                SELECT RAISE(FAIL, 'settings write failed');
            END
            """
        )
        with pytest.raises(aiosqlite.IntegrityError, match="settings write failed"):
            await guild_settings_repository.set_value(1, WELCOME_AVATAR, False)
        await audit_log_repository.add_log_entry(1, 2, "spam_timeout", "spam")

        async with observer.execute("SELECT COUNT(*) FROM moderation_log") as cursor:
            assert await cursor.fetchone() == (1,)
        async with observer.execute("SELECT COUNT(*) FROM guild_settings") as cursor:
            assert await cursor.fetchone() == (0,)


def test_a_reader_cannot_define_a_different_default_for_an_existing_setting() -> None:
    caller_setting = replace(ANTI_SPAM_MULTI_CHANNEL, default=not ANTI_SPAM_MULTI_CHANNEL.default)
    with pytest.raises(ValueError, match="Use the registered guild setting"):
        SettingsManager().get(1, caller_setting)


async def test_legacy_guild_rows_reload_as_typed_settings(db_path: Path) -> None:
    async with aiosqlite.connect(db_path) as conn:
        await conn.executemany(
            "INSERT INTO guild_settings (guild_id, section, key, value_json) VALUES (?, ?, ?, ?)",
            [
                (1, "common", "log_channel_id", '"101"'),
                (1, "anti_spam", "allowed_channel_ids", '[102, "103", "invalid"]'),
                (1, "verification", "verified_role_id", "104"),
                (1, "verification", "new_account_days", '"10"'),
                (1, "welcome", "message", '"Welcome!"'),
                (2, "welcome", "message", '"Old text"'),
                (2, "welcome", "desc", '""'),
            ],
        )
        await conn.commit()

    settings = SettingsManager()
    await settings.load_cache()

    assert settings.get(1, LOG_CHANNEL_ID) == 101
    assert settings.get(1, ANTI_SPAM_ALLOWED_CHANNEL_IDS) == (102, 103)
    assert settings.get(1, VERIFICATION_VERIFIED_ROLE_ID) == 104
    assert settings.get(1, VERIFICATION_NEW_ACCOUNT_DAYS) == 10
    assert settings.get(1, WELCOME_DESCRIPTION) == "Welcome!"
    assert settings.get(2, WELCOME_DESCRIPTION) == ""


async def test_concurrent_warning_toggles_each_flip_the_current_state(db_path: Path) -> None:
    await warning_repository.set_warning("reminder", {"guild_id": 1, "active": False})

    results = await asyncio.gather(
        warning_repository.toggle_warning("reminder"),
        warning_repository.toggle_warning("reminder"),
    )

    assert sorted(results) == [False, True]
    assert (await warning_repository.get_all_data())["reminder"]["active"] is False

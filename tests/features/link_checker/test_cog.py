from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
import pytest
from discord.ext import commands

from admin.console import AdminConsole
from core.guild_setting_definitions import LINK_CHECKER_ENABLED, WHITELIST
from core.guild_settings import GuildSettings
from features.link_checker.cog import LinkChecker


@pytest.mark.asyncio
async def test_whitelisted_user_is_not_checked(settings_database: Path) -> None:
    """
    共用白名單中的使用者不應觸發網址或詐騙圖片檢查。
    """
    await GuildSettings.set(100, LINK_CHECKER_ENABLED, True)
    await GuildSettings.set(100, WHITELIST, (200,))

    cog = object.__new__(LinkChecker)
    cog.is_qr_code_check_enabled = Mock()
    message = SimpleNamespace(
        author=SimpleNamespace(id=200, bot=False),
        guild=SimpleNamespace(id=100),
    )

    await cog.on_message(message)

    cog.is_qr_code_check_enabled.assert_not_called()


async def test_console_keyword_changes_apply_to_previously_checked_url(
    settings_database: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GOOGLE_SAFE_BROWSING_KEY", raising=False)
    await GuildSettings.set(100, LINK_CHECKER_ENABLED, True)
    message = SimpleNamespace(
        author=SimpleNamespace(id=200, bot=False),
        guild=SimpleNamespace(id=100),
        content="https://example.com/local-test-keyword",
        attachments=[],
        reply=AsyncMock(),
    )
    async with commands.Bot(command_prefix="!", intents=discord.Intents.none()) as bot:
        checker = LinkChecker(bot)
        await bot.add_cog(checker)
        console = AdminConsole(bot)

        await checker.on_message(message)
        message.reply.assert_not_awaited()

        await console._handle_command("admin keyword add local-test-keyword")
        await checker.on_message(message)
        message.reply.assert_awaited_once()
        assert message.content in message.reply.await_args.args[0]

        await console._handle_command("admin keyword remove local-test-keyword")
        await checker.on_message(message)
        message.reply.assert_awaited_once()

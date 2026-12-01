from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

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

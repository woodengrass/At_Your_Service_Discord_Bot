import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from core.guild_setting_definitions import ANTI_SPAM_ENABLED
from core.guild_settings import GuildSettings, SettingsManager
from features.anti_spam.panel import AntiSpamToggleView


async def test_two_open_panels_each_flip_the_committed_switch(settings_database: Path) -> None:
    guild_id = 100
    await GuildSettings.set(guild_id, ANTI_SPAM_ENABLED, True)
    first = AntiSpamToggleView(guild_id, on_back=AsyncMock())
    second = AntiSpamToggleView(guild_id, on_back=AsyncMock())

    async def click(view: AntiSpamToggleView) -> None:
        interaction = SimpleNamespace(
            guild=SimpleNamespace(id=guild_id),
            response=SimpleNamespace(edit_message=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )
        button = next(item for item in view.children if item.custom_id == "master")
        await button.callback(interaction)

    await asyncio.gather(click(first), click(second))

    reloaded = SettingsManager()
    await reloaded.load_cache()
    assert reloaded.get(guild_id, ANTI_SPAM_ENABLED) is True
    assert GuildSettings.get(guild_id, ANTI_SPAM_ENABLED) is True

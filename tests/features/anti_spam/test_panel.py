import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from core.guild_setting_definitions import (
    ANTI_SPAM_ENABLED,
    ANTI_SPAM_MULTI_CHANNEL,
    ANTI_SPAM_SAME_CHANNEL,
    LANGUAGE,
    Setting,
)
from core.guild_settings import GuildSettings, SettingsManager
from features.anti_spam.panel import AntiSpamToggleView


@pytest.mark.parametrize(
    ("custom_id", "setting", "feature"),
    [
        ("master", ANTI_SPAM_ENABLED, "Master Switch"),
        ("multi", ANTI_SPAM_MULTI_CHANNEL, "Multi-Channel"),
    ],
)
async def test_two_open_panels_each_flip_the_committed_switch(
    settings_database: Path, custom_id: str, setting: Setting[bool], feature: str,
) -> None:
    guild_id = 100
    await GuildSettings.set(guild_id, LANGUAGE, "en-US")
    await GuildSettings.set(guild_id, setting, True)
    await GuildSettings.set(guild_id, ANTI_SPAM_SAME_CHANNEL, False)
    first = AntiSpamToggleView(guild_id, on_back=AsyncMock())
    second = AntiSpamToggleView(guild_id, on_back=AsyncMock())

    def find_button(view: AntiSpamToggleView, button_id: str) -> discord.ui.Button:
        return next(
            item for item in view.children if isinstance(item, discord.ui.Button) and item.custom_id == button_id
        )

    first_button = find_button(first, custom_id)
    second_button = find_button(second, custom_id)
    for button in (first_button, second_button):
        assert (button.label, button.style) == (f"{feature}: ON", discord.ButtonStyle.success)
    neighbor = find_button(first, "single")
    assert (neighbor.label, neighbor.style) == ("Same-Channel: OFF", discord.ButtonStyle.danger)

    async def click(button: discord.ui.Button) -> str:
        interaction = SimpleNamespace(
            guild=SimpleNamespace(id=guild_id),
            response=SimpleNamespace(edit_message=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )
        await button.callback(interaction)
        interaction.followup.send.assert_awaited_once()
        assert interaction.followup.send.await_args.kwargs == {"ephemeral": True}
        return interaction.followup.send.await_args.args[0]

    confirmations = await asyncio.gather(click(first_button), click(second_button))
    assert sorted(confirmations) == [f"{feature} changed to: OFF", f"{feature} changed to: ON"]

    reloaded = SettingsManager()
    await reloaded.load_cache()
    assert reloaded.get(guild_id, setting) is True
    assert reloaded.get(guild_id, ANTI_SPAM_SAME_CHANNEL) is False
    assert GuildSettings.get(guild_id, setting) is True

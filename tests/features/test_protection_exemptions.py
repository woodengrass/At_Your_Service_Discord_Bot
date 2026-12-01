from pathlib import Path

import pytest

from core.guild_settings import GuildSettings


@pytest.mark.asyncio
async def test_protection_exemption_follows_the_current_guild_whitelist(settings_database: Path) -> None:
    guild, other_guild, user, other_user = 100, 200, 300, 400
    await GuildSettings.add_whitelist(guild, user)
    await GuildSettings.add_whitelist(other_guild, other_user)

    assert GuildSettings.is_protection_exempt(guild, user)
    assert not GuildSettings.is_protection_exempt(other_guild, user)
    assert not GuildSettings.is_protection_exempt(guild, other_user)

    await GuildSettings.remove_whitelist(guild, user)
    assert not GuildSettings.is_protection_exempt(guild, user)
    assert GuildSettings.is_protection_exempt(other_guild, other_user)

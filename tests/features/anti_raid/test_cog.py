from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from core.guild_setting_definitions import ANTI_RAID_ENABLED, LOG_CHANNEL_ID
from core.guild_settings import GuildSettings
from core.i18n import i18n
from features.anti_raid import cog


async def test_raid_alerts_once_per_wave_and_rearms_each_guild_independently(
    settings_database: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [100.0]
    monkeypatch.setattr(cog, "time", SimpleNamespace(time=lambda: clock[0]))
    monkeypatch.setattr(cog, "JOIN_THRESHOLD", 3)
    monkeypatch.setattr(cog, "JOIN_WINDOW_SECONDS", 60)
    monitor = object.__new__(cog.AntiRaid)
    monitor.recent_joins = {}
    monitor.raid_alerted = set()
    alert_channels = {100: SimpleNamespace(send=AsyncMock()), 200: SimpleNamespace(send=AsyncMock())}
    members = {}
    for guild_id, channel in alert_channels.items():
        await GuildSettings.set(guild_id, ANTI_RAID_ENABLED, True)
        await GuildSettings.set(guild_id, LOG_CHANNEL_ID, 300)
        guild = SimpleNamespace(id=guild_id, name=f"guild-{guild_id}", get_channel={300: channel}.get)
        members[guild_id] = SimpleNamespace(guild=guild)

    a, b = (alert_channels[guild_id].send for guild_id in (100, 200))
    for guild_id in (100, 100, 200):
        await monitor.on_member_join(members[guild_id])
    a.assert_not_awaited()
    b.assert_not_awaited()

    for guild_id in (100, 100, 200, 200):
        await monitor.on_member_join(members[guild_id])
    a.assert_awaited_once_with(i18n.get_text("messages.raid_alert", 100, count=3, seconds=60))
    b.assert_awaited_once_with(i18n.get_text("messages.raid_alert", 200, count=3, seconds=60))

    clock[0] += 61
    for _ in range(2):
        await monitor.on_member_join(members[100])
    assert a.await_count == 1
    await monitor.on_member_join(members[100])
    assert a.await_count == 2
    assert b.await_count == 1
    a.assert_awaited_with(i18n.get_text("messages.raid_alert", 100, count=3, seconds=60))

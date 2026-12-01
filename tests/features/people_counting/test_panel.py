from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.guild_setting_definitions import PEOPLE_COUNTING_CHANNEL_ID, PEOPLE_COUNTING_LAST_COUNT
from core.guild_settings import GuildSettings, SettingsManager
from core.i18n import i18n
from features.people_counting import cog, panel


def _make_interaction(channel: SimpleNamespace) -> SimpleNamespace:
    """建立人數統計頻道選擇 callback 所需的最小互動物件。"""
    return SimpleNamespace(
        guild=SimpleNamespace(
            get_channel=MagicMock(return_value=channel),
            member_count=42,
        ),
        response=SimpleNamespace(
            edit_message=AsyncMock(),
            send_message=AsyncMock(),
        ),
        followup=SimpleNamespace(send=AsyncMock()),
    )


@pytest.mark.asyncio
async def test_scheduled_update_retries_a_failed_initial_channel_rename(
    settings_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """首次改名失敗時應保留頻道設定，且不可更新最後成功人數。"""
    monkeypatch.setattr(cog, "EDIT_STAGGER_SECONDS", 0)
    renamed = []

    async def edit(*, name):
        renamed.append(name)
        if len(renamed) == 1:
            raise RuntimeError("rename failed")
        channel.name = name

    channel = SimpleNamespace(id=300, mention="<#300>", name="old name", edit=edit)
    interaction = _make_interaction(channel)
    interaction.guild.name = "Guild"
    parent_view = MagicMock()
    channel_select = panel.PeopleCountChannelSelect(100, parent_view)
    channel_select._values = [SimpleNamespace(id=300)]

    await channel_select.callback(interaction)

    await GuildSettings.load_cache()
    assert GuildSettings.get(100, PEOPLE_COUNTING_CHANNEL_ID) == 300
    assert GuildSettings.get(100, PEOPLE_COUNTING_LAST_COUNT) is None
    interaction.response.send_message.assert_awaited_once_with(
        i18n.get_text("messages.people_counting_update_retry", 100), ephemeral=True,
    )
    interaction.response.edit_message.assert_not_awaited()
    interaction.followup.send.assert_not_awaited()
    assert channel.name == "old name"

    updater = object.__new__(cog.PeopleCounting)
    updater.bot = SimpleNamespace(get_guild={100: interaction.guild}.get)
    await updater.count_update_task()

    expected_name = i18n.get_text("messages.count_channel_name", 100, count=42)
    assert renamed == [expected_name, expected_name]
    assert channel.name == expected_name
    reloaded = SettingsManager()
    await reloaded.load_cache()
    assert reloaded.get(100, PEOPLE_COUNTING_CHANNEL_ID) == 300
    assert reloaded.get(100, PEOPLE_COUNTING_LAST_COUNT) == 42


@pytest.mark.asyncio
async def test_channel_rename_success_updates_last_count(
    settings_database: Path,
) -> None:
    """成功改名後才應記錄最後成功更新的人數。"""
    async def rename_before_saving_count(*, name: str) -> None:
        assert GuildSettings.get(100, PEOPLE_COUNTING_CHANNEL_ID) == 300
        assert GuildSettings.get(100, PEOPLE_COUNTING_LAST_COUNT) is None

    channel = SimpleNamespace(
        id=300,
        mention="<#300>",
        edit=AsyncMock(side_effect=rename_before_saving_count),
    )
    interaction = _make_interaction(channel)
    parent_view = MagicMock()
    channel_select = panel.PeopleCountChannelSelect(100, parent_view)
    channel_select._values = [SimpleNamespace(id=300)]

    await channel_select.callback(interaction)

    await GuildSettings.load_cache()
    assert GuildSettings.get(100, PEOPLE_COUNTING_CHANNEL_ID) == 300
    assert GuildSettings.get(100, PEOPLE_COUNTING_LAST_COUNT) == 42
    interaction.response.edit_message.assert_awaited_once()
    interaction.followup.send.assert_awaited_once()

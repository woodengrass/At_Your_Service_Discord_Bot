from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from core.config import CONFIG
from core.guild_setting_definitions import (
    ANTI_SPAM_ALLOWED_CHANNEL_IDS,
    ANTI_SPAM_ENABLED,
    ANTI_SPAM_SAME_CHANNEL,
    WHITELIST,
)
from core.guild_settings import GuildSettings
from core.i18n import i18n
from features.anti_spam import cog as anti_spam_cog
from features.anti_spam.cog import AntiSpam
from features.anti_spam.panel import AntiSpamToggleView


def _make_message(channel_id: int) -> SimpleNamespace:
    """
    建立防洗版測試所需的最小訊息物件。

    Args:
        channel_id: 訊息所在頻道 ID

    Returns:
        SimpleNamespace，模擬 Discord 訊息
    """
    return SimpleNamespace(
        content="repeat",
        author=SimpleNamespace(id=200, bot=False),
        guild=SimpleNamespace(id=100, name="Guild", me=SimpleNamespace(
            guild_permissions=SimpleNamespace(moderate_members=False),
        )),
        channel=SimpleNamespace(id=channel_id),
        delete=AsyncMock(),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(("multi", "single"), [(False, True), (True, False)])
async def test_unset_subswitches_display_the_enforced_global_default(
    settings_database: Path, monkeypatch: pytest.MonkeyPatch, multi: bool, single: bool,
) -> None:
    monkeypatch.setitem(CONFIG, "anti_spam", {
        "enable_multi_channel": multi,
        "enable_same_channel": single,
    })
    await GuildSettings.set(100, ANTI_SPAM_ENABLED, True)
    view = AntiSpamToggleView(100, on_back=AsyncMock())
    buttons = {button.custom_id: button for button in view.children}
    for name, label_key, enabled, channel_ids in (
        ("multi", "ui.spam_multi", multi, range(300, 300 + anti_spam_cog.SPAM_CHANNEL_THRESHOLD)),
        ("single", "ui.spam_single", single, [300] * anti_spam_cog.SPAM_SAME_CHANNEL_THRESHOLD),
    ):
        cog = object.__new__(AntiSpam)
        cog.message_history = {}
        messages = [_make_message(channel_id) for channel_id in channel_ids]
        for message in messages:
            await cog.on_message(message)

        assert [message.delete.await_count for message in messages] == [int(enabled)] * len(messages)
        state = i18n.get_text("ui.state_on" if enabled else "ui.state_off", 100)
        assert buttons[name].label == f"{i18n.get_text(label_key, 100)}: {state}"
        assert buttons[name].style == (discord.ButtonStyle.success if enabled else discord.ButtonStyle.danger)


@pytest.mark.asyncio
async def test_only_non_allowed_channels_contribute_to_spam_detection(settings_database: Path) -> None:
    await GuildSettings.set(100, ANTI_SPAM_ENABLED, True)
    await GuildSettings.set(100, ANTI_SPAM_SAME_CHANNEL, True)
    await GuildSettings.set(100, ANTI_SPAM_ALLOWED_CHANNEL_IDS, (300,))
    cog = object.__new__(AntiSpam)
    cog.message_history = {}

    allowed = [_make_message(300) for _ in range(anti_spam_cog.SPAM_SAME_CHANNEL_THRESHOLD)]
    ordinary = [_make_message(301) for _ in range(anti_spam_cog.SPAM_SAME_CHANNEL_THRESHOLD)]
    for allowed_message, ordinary_message in zip(allowed, ordinary, strict=True):
        await cog.on_message(allowed_message)
        await cog.on_message(ordinary_message)

    assert all(message.delete.await_count == 0 for message in allowed)
    assert all(message.delete.await_count == 1 for message in ordinary)


@pytest.mark.asyncio
async def test_whitelisted_user_is_not_recorded(settings_database: Path) -> None:
    """
    共用白名單中的使用者不應進入防洗版歷史紀錄。
    """
    await GuildSettings.set(100, ANTI_SPAM_ENABLED, True)
    await GuildSettings.set(100, WHITELIST, (200,))
    cog = object.__new__(AntiSpam)
    cog.message_history = {}

    await cog.on_message(_make_message(301))

    assert cog.message_history == {}


def _make_repeat_message(guild_id: int, channel_id: int, user_id: int) -> SimpleNamespace:
    """
    建立同頻道重複洗版測試所需的最小訊息物件。

    Args:
        guild_id: 伺服器 ID
        channel_id: 訊息所在頻道 ID
        user_id: 發送訊息的使用者 ID

    Returns:
        SimpleNamespace，模擬 Discord 訊息
    """
    return SimpleNamespace(
        content="repeat",
        author=SimpleNamespace(id=user_id, bot=False),
        guild=SimpleNamespace(id=guild_id),
        channel=SimpleNamespace(id=channel_id),
    )


@pytest.mark.asyncio
async def test_same_user_across_guilds_does_not_share_spam_count(settings_database: Path) -> None:
    """
    保護文件記載的 (guild_id, user_id) key 設計：訊息追蹤字典必須以
    (guild_id, user_id) 為 key，而不能只用 user_id。若只用 user_id 為 key，
    同一使用者在不同伺服器的重複訊息會被誤加總，導致在伺服器 B 才發第一則
    訊息就被誤判為洗版而觸發處置——這是修過的真實 bug，不得改回。
    """
    cog = object.__new__(AntiSpam)
    cog.message_history = {}
    cog.take_action = AsyncMock()

    guild_a, guild_b, user_id, channel_id = 100, 500, 200, 301
    await GuildSettings.set(guild_a, ANTI_SPAM_ENABLED, True)
    await GuildSettings.set(guild_b, ANTI_SPAM_ENABLED, True)
    threshold = anti_spam_cog.SPAM_SAME_CHANNEL_THRESHOLD

    # 使用者在伺服器 A 累積到門檻減一，尚未觸發。
    for _ in range(threshold - 1):
        await cog.on_message(_make_repeat_message(guild_a, channel_id, user_id))

    assert len(cog.message_history[(guild_a, user_id)]) == threshold - 1
    cog.take_action.assert_not_called()

    # 同一使用者於伺服器 B 首次發言，應獨立計數，不應繼承伺服器 A 的累積量。
    await cog.on_message(_make_repeat_message(guild_b, channel_id, user_id))

    assert len(cog.message_history[(guild_b, user_id)]) == 1
    cog.take_action.assert_not_called()

    # 伺服器 A 累積達到門檻，才應觸發洗版處置。
    await cog.on_message(_make_repeat_message(guild_a, channel_id, user_id))

    cog.take_action.assert_awaited_once()
    assert len(cog.message_history[(guild_a, user_id)]) == 0

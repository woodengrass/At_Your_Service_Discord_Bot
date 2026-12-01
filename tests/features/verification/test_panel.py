from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import aiosqlite
import discord
import pytest

from core.guild_setting_definitions import (
    VERIFICATION_CHANNEL_ID,
    VERIFICATION_ENABLED,
    VERIFICATION_RESTRICTED_ROLE_ID,
    VERIFICATION_REVIEW_ROLE_ID,
    VERIFICATION_VERIFIED_ROLE_ID,
    Setting,
)
from core.guild_settings import GuildSettings, SettingsManager
from features.verification import panel, service


def _make_interaction() -> SimpleNamespace:
    """建立設定選擇 callback 測試所需的最小互動物件。"""
    return SimpleNamespace(
        response=SimpleNamespace(edit_message=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("option", "setting", "selector_type"),
    [
        ("restricted_role", VERIFICATION_RESTRICTED_ROLE_ID, discord.ui.RoleSelect),
        ("verified_role", VERIFICATION_VERIFIED_ROLE_ID, discord.ui.RoleSelect),
        ("review_role", VERIFICATION_REVIEW_ROLE_ID, discord.ui.RoleSelect),
        ("verify_channel", VERIFICATION_CHANNEL_ID, discord.ui.ChannelSelect),
    ],
)
async def test_verification_menu_saves_only_the_selected_setting(
    settings_database: Path,
    option: str,
    setting: Setting[int | None],
    selector_type: type[discord.ui.RoleSelect] | type[discord.ui.ChannelSelect],
) -> None:
    original = {
        VERIFICATION_RESTRICTED_ROLE_ID: 201,
        VERIFICATION_VERIFIED_ROLE_ID: 202,
        VERIFICATION_REVIEW_ROLE_ID: 203,
        VERIFICATION_CHANNEL_ID: 204,
    }
    for field, value in original.items():
        await GuildSettings.set(100, field, value)
    persisted = SettingsManager()
    await persisted.load_cache()
    expected = persisted.get_overview(100)

    view = panel.VerificationSettingView(100, AsyncMock())
    menu = next(item for item in view.children if isinstance(item, discord.ui.Select))
    assert option in {item.value for item in menu.options}
    menu._values = [option]
    opening = _make_interaction()
    await menu.callback(opening)
    submenu = opening.response.edit_message.await_args.kwargs["view"]
    selector, = [item for item in submenu.children if isinstance(item, selector_type)]
    selected_id = original[setting] + 100
    selector._values = [SimpleNamespace(id=selected_id)]
    interaction = _make_interaction()
    await selector.callback(interaction)

    await persisted.load_cache()
    expected["modules"][setting.section][setting.key] = selected_id
    assert persisted.get_overview(100) == expected
    interaction.response.edit_message.assert_awaited_once()
    refreshed = interaction.response.edit_message.await_args.kwargs
    assert refreshed["content"] is None
    assert refreshed["view"] is view
    new_mention = f"<#{selected_id}>" if selector_type is discord.ui.ChannelSelect else f"<@&{selected_id}>"
    assert any(new_mention in field.value for field in refreshed["embed"].fields)
    interaction.followup.send.assert_awaited_once()


async def test_lockdown_restores_roles_and_permissions_when_enabled_cannot_be_saved(settings_database: Path) -> None:
    guild = SimpleNamespace(id=620, default_role=object())
    verified = MagicMock(id=621, guild=guild, managed=False)
    restricted = MagicMock(id=622, guild=guild, managed=False)
    verified.is_default.return_value = restricted.is_default.return_value = False
    bot_role, member_role = MagicMock(), MagicMock()
    bot_role.__le__.return_value = member_role.__ge__.return_value = False
    guild.me = SimpleNamespace(
        top_role=bot_role, guild_permissions=SimpleNamespace(manage_roles=True, manage_channels=True)
    )
    member = SimpleNamespace(
        id=623, bot=False, roles=[], top_role=member_role, guild_permissions=SimpleNamespace(administrator=False)
    )
    member.add_roles = AsyncMock(side_effect=lambda role, **kwargs: member.roles.append(role))
    member.remove_roles = AsyncMock(side_effect=lambda role, **kwargs: member.roles.remove(role))
    guild.members = [member]

    channel = MagicMock(spec=discord.TextChannel)
    channel.id = 624
    channel.guild, channel.category = guild, None
    channel.is_news.return_value = False
    channel.permissions_for.return_value = discord.Permissions(manage_channels=True)
    original = discord.PermissionOverwrite(send_messages=True, view_channel=True)
    channel.overwrites = {guild.default_role: original}
    channel.overwrites_for.side_effect = lambda target: discord.PermissionOverwrite.from_pair(
        *channel.overwrites.get(target, discord.PermissionOverwrite()).pair()
    )

    async def set_permissions(target, *, overwrite):
        if overwrite is None:
            channel.overwrites.pop(target, None)
        else:
            channel.overwrites[target] = overwrite

    channel.set_permissions = AsyncMock(side_effect=set_permissions)
    guild.text_channels = [channel]
    guild.get_channel = {channel.id: channel}.get
    guild.get_role = {verified.id: verified, restricted.id: restricted}.get
    await GuildSettings.set(guild.id, VERIFICATION_VERIFIED_ROLE_ID, verified.id)
    await GuildSettings.set(guild.id, VERIFICATION_RESTRICTED_ROLE_ID, restricted.id)
    await GuildSettings.set(guild.id, VERIFICATION_CHANNEL_ID, channel.id)
    await GuildSettings.set(guild.id, VERIFICATION_ENABLED, False)
    async with aiosqlite.connect(settings_database) as conn:
        await conn.execute(
            """
            CREATE TRIGGER reject_enabled BEFORE INSERT ON guild_settings
            WHEN NEW.section = 'verification' AND NEW.key = 'enabled'
            BEGIN
                SELECT RAISE(ABORT, 'enabled storage failed');
            END
            """
        )
    interaction = SimpleNamespace(
        guild=guild,
        response=SimpleNamespace(defer=AsyncMock()),
        edit_original_response=AsyncMock(),
        followup=SimpleNamespace(send=AsyncMock()),
    )
    view = panel.VerificationLockdownConfirmView(guild.id, panel.VerificationSettingView(guild.id, AsyncMock()))

    await view.confirm(interaction)

    member.add_roles.assert_awaited_once()
    assert member.roles == []
    assert channel.overwrites == {guild.default_role: original}
    reloaded = SettingsManager()
    await reloaded.load_cache()
    assert reloaded.get(guild.id, VERIFICATION_ENABLED) is False
    interaction.followup.send.assert_awaited_once_with(
        "驗證系統啟用失敗，本次變更已回復，系統維持停用。請檢查機器人權限與身分組階級。", ephemeral=True
    )


async def test_lockdown_only_changes_public_ordinary_text_channels(
    settings_database: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(service, "LOCKDOWN_API_DELAY_SECONDS", 0)
    everyone = object()
    guild = SimpleNamespace(id=100, default_role=everyone, members=[])
    guild.me = SimpleNamespace(
        top_role=10, guild_permissions=discord.Permissions(manage_roles=True, manage_channels=True),
    )
    verified = MagicMock(guild=guild, managed=False)
    verified.is_default.return_value = False
    verified.__ge__.return_value = False
    restricted = MagicMock(guild=guild, managed=False)
    restricted.is_default.return_value = False
    restricted.__ge__.return_value = False

    def text_channel(channel_id, *, visible=None, category=None, news=False):
        channel = MagicMock(spec=discord.TextChannel, guild=guild, id=channel_id, category=category)
        channel.is_news.return_value = news
        channel.permissions_for.return_value = discord.Permissions(manage_channels=True)
        channel.overwrites = {everyone: discord.PermissionOverwrite(view_channel=visible, send_messages=True)}
        channel.overwrites_for.side_effect = lambda target: discord.PermissionOverwrite.from_pair(
            *channel.overwrites.get(target, discord.PermissionOverwrite()).pair(),
        )
        channel.set_permissions = AsyncMock()
        return channel

    private_category = SimpleNamespace(overwrites_for=lambda role: discord.PermissionOverwrite(view_channel=False))
    ordinary = text_channel(200, visible=True)
    excluded = [
        text_channel(201, visible=False),
        text_channel(202, category=private_category),
        text_channel(203, news=True),
        text_channel(204),
    ]
    voice = MagicMock(spec=discord.VoiceChannel)
    guild.text_channels = [ordinary, *excluded]
    guild.channels = [*guild.text_channels, voice]
    await GuildSettings.set(100, VERIFICATION_ENABLED, False)

    async def save_enabled():
        await GuildSettings.set(100, VERIFICATION_ENABLED, True)

    result = await service.lockdown_and_grandfather(guild, restricted, verified, 204, save_enabled=save_enabled)

    assert result["success"] is True
    assert result["channel_count"] == 1
    changes = ordinary.set_permissions.await_args_list
    assert [call.args[0] for call in changes] == [everyone, verified]
    assert [call.kwargs["overwrite"].send_messages for call in changes] == [False, True]
    assert changes[0].kwargs["overwrite"].view_channel is True
    for channel in [*excluded, voice]:
        channel.set_permissions.assert_not_called()
    assert GuildSettings.get(100, VERIFICATION_ENABLED) is True

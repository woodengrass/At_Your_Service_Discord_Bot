from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import aiosqlite
import discord
import pytest

from core.guild_settings import GuildSettings
from core.guild_settings_repository import get_all_data
from features.verification import panel


def _make_interaction() -> SimpleNamespace:
    """建立設定選擇 callback 測試所需的最小互動物件。"""
    return SimpleNamespace(
        response=SimpleNamespace(edit_message=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("config_key", "placeholder_key"),
    [
        ("restricted_role_id", "ui.verification_select_restricted_role"),
        ("verified_role_id", "ui.verification_select_verified_role"),
        ("review_role_id", "ui.verification_select_review_role"),
    ],
)
async def test_role_config_select_updates_requested_config_key(
    monkeypatch: pytest.MonkeyPatch,
    config_key: str,
    placeholder_key: str,
) -> None:
    """身分組選擇器應只更新建構子指定的驗證設定欄位。"""
    parent_view = MagicMock()
    role_select = panel.VerificationRoleConfigSelect(100, parent_view, config_key, placeholder_key)
    role_select._values = [SimpleNamespace(id=200)]
    set_module_config = AsyncMock()
    monkeypatch.setattr(panel.GuildSettings, "set_module_config", set_module_config)
    interaction = _make_interaction()

    await role_select.callback(interaction)

    set_module_config.assert_awaited_once_with(100, "verification", config_key, 200)
    interaction.response.edit_message.assert_awaited_once_with(
        content=None, embed=parent_view.get_embed(), view=parent_view
    )
    interaction.followup.send.assert_awaited_once()


@pytest.mark.asyncio
async def test_channel_config_select_keeps_channel_specific_config_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """頻道選擇器應維持獨立元件型別並更新驗證頻道設定。"""
    parent_view = MagicMock()
    channel_select = panel.VerificationChannelConfigSelect(100, parent_view)
    channel_select._values = [SimpleNamespace(id=300)]
    set_module_config = AsyncMock()
    monkeypatch.setattr(panel.GuildSettings, "set_module_config", set_module_config)
    interaction = _make_interaction()

    await channel_select.callback(interaction)

    set_module_config.assert_awaited_once_with(100, "verification", "verify_channel_id", 300)
    interaction.response.edit_message.assert_awaited_once_with(
        content=None, embed=parent_view.get_embed(), view=parent_view
    )


async def test_lockdown_restores_roles_and_permissions_when_enabled_cannot_be_saved(bot_database: Path) -> None:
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
    for key, value in (
        ("verified_role_id", verified.id),
        ("restricted_role_id", restricted.id),
        ("verify_channel_id", channel.id),
        ("enabled", False),
    ):
        await GuildSettings.set_module_config(guild.id, "verification", key, value)
    async with aiosqlite.connect(bot_database) as conn:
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
    assert (await get_all_data())[str(guild.id)]["modules"]["verification"]["enabled"] is False
    interaction.followup.send.assert_awaited_once_with(
        "驗證系統啟用失敗，本次變更已回復，系統維持停用。請檢查機器人權限與身分組階級。", ephemeral=True
    )

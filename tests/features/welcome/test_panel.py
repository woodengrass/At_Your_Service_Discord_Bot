from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

from core.guild_setting_definitions import (
    WELCOME_AVATAR,
    WELCOME_CHANNEL_ID,
    WELCOME_DESCRIPTION,
    WELCOME_FOOTER,
    WELCOME_TITLE,
)
from core.guild_settings import GuildSettings, SettingsManager
from core.i18n import i18n
from features.welcome.cog import WelcomeListener
from features.welcome.panel import WelcomeSettingView


def _interaction(*values: str) -> SimpleNamespace:
    return SimpleNamespace(
        data={"values": list(values)},
        response=SimpleNamespace(edit_message=AsyncMock(), send_modal=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )


async def test_welcome_callbacks_confirm_the_saved_values_and_join_uses_them(settings_database: Path) -> None:
    guild_id = 100
    await GuildSettings.set(guild_id, WELCOME_AVATAR, False)
    await GuildSettings.set(guild_id, WELCOME_CHANNEL_ID, 200)
    view = WelcomeSettingView(guild_id)
    menu = next(item for item in view.children if isinstance(item, discord.ui.Select))
    open_content = _interaction("edit_msg")
    await menu.callback(open_content)
    modal = open_content.response.send_modal.await_args.args[0]
    modal.title_input._value = " Hello [username] "
    modal.desc_input._value = " Welcome [user] to [server] "
    modal.footer_input._value = " Member [people] "
    save_content = _interaction()
    await modal.on_submit(save_content)

    reloaded = SettingsManager()
    await reloaded.load_cache()
    assert reloaded.get(guild_id, WELCOME_TITLE) == "Hello [username]"
    assert reloaded.get(guild_id, WELCOME_DESCRIPTION) == "Welcome [user] to [server]"
    assert reloaded.get(guild_id, WELCOME_FOOTER) == "Member [people]"
    save_content.followup.send.assert_awaited_once_with(
        i18n.get_text("messages.welcome_content_saved", guild_id), ephemeral=True,
    )
    assert save_content.response.edit_message.await_args.kwargs["view"] is view

    open_channel = _interaction("set_channel")
    await menu.callback(open_channel)
    channel_view = open_channel.response.edit_message.await_args.kwargs["view"]
    channel_select = next(item for item in channel_view.children if isinstance(item, discord.ui.ChannelSelect))
    channel_select._values = [SimpleNamespace(id=201)]
    save_channel = _interaction()
    await channel_select.callback(save_channel)
    await reloaded.load_cache()
    assert reloaded.get(guild_id, WELCOME_CHANNEL_ID) == 201
    save_channel.followup.send.assert_awaited_once_with(
        i18n.get_text("messages.welcome_channel_saved", guild_id, channel="<#201>"), ephemeral=True,
    )
    assert save_channel.response.edit_message.await_args.kwargs["embed"].fields[0].value == "<#201>"

    toggle_avatar = next(item for item in view.children if isinstance(item, discord.ui.Button))
    save_avatar = _interaction()
    await toggle_avatar.callback(save_avatar)
    await reloaded.load_cache()
    assert reloaded.get(guild_id, WELCOME_AVATAR) is True
    save_avatar.followup.send.assert_awaited_once_with(
        i18n.get_text("messages.welcome_avatar_state", guild_id, state=i18n.get_text("ui.state_on", guild_id)),
        ephemeral=True,
    )
    avatar_panel = save_avatar.response.edit_message.await_args.kwargs["embed"]
    assert avatar_panel.fields[1].value == i18n.get_text("messages.status_enabled", guild_id)

    await GuildSettings.load_cache()
    old_channel, new_channel = SimpleNamespace(send=AsyncMock()), SimpleNamespace(send=AsyncMock())
    guild = SimpleNamespace(id=guild_id, name="Test guild", get_channel={200: old_channel, 201: new_channel}.get)
    user = SimpleNamespace(
        guild=guild, mention="<@300>", display_name="Mina", display_avatar=SimpleNamespace(url="https://example.com/a"),
    )
    guild.members = [object(), user]
    await WelcomeListener(None).on_member_join(user)

    old_channel.send.assert_not_awaited()
    new_channel.send.assert_awaited_once()
    welcome = new_channel.send.await_args.kwargs
    assert welcome["content"] == "<@300>"
    assert welcome["embed"].title == "Hello Mina"
    assert welcome["embed"].description == "Welcome <@300> to Test guild"
    assert welcome["embed"].footer.text == "Member 2"
    assert welcome["embed"].thumbnail.url == "https://example.com/a"

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
import pytest

from core.i18n import i18n
from features.tickets.repository import get_all_data
from features.tickets.service import TicketStore
from features.tickets.views import TicketControlView, TicketOpenButton


async def test_failed_ticket_pin_removes_created_channel_and_replies(bot_database: Path) -> None:
    denied = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "cannot pin")
    message = SimpleNamespace(id=5, pin=AsyncMock(side_effect=denied))
    channel = SimpleNamespace(id=4, send=AsyncMock(return_value=message), delete=AsyncMock())
    category = SimpleNamespace(name="客服單", channels=[channel], delete=AsyncMock())
    guild = SimpleNamespace(
        id=1001,
        categories=[],
        default_role=object(),
        me=object(),
        create_category=AsyncMock(return_value=category),
        create_text_channel=AsyncMock(return_value=channel),
    )
    user = Mock(id=3, mention="<@3>")
    user.name = "member"
    interaction = SimpleNamespace(
        guild=guild,
        user=user,
        response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
        edit_original_response=AsyncMock(),
        followup=SimpleNamespace(send=AsyncMock()),
    )
    view = TicketOpenButton(None, "Support", guild.id)

    await view.open_ticket.callback(interaction)

    channel.delete.assert_awaited_once()
    category.delete.assert_awaited_once()
    assert await get_all_data() == {}
    interaction.edit_original_response.assert_awaited_once_with(content="無法建立客服單頻道，請聯絡管理員。")


@pytest.mark.parametrize("control_install_fails", [False, True])
async def test_ticket_creation_persists_ids_and_rolls_back_if_controls_fail(
    bot_database: Path, monkeypatch: pytest.MonkeyPatch, control_install_fails: bool,
) -> None:
    monkeypatch.setattr(TicketStore, "data", {})
    states_when_installing_controls = []
    installed_views = []

    async def install_controls(*, view):
        states_when_installing_controls.append(await get_all_data())
        installed_views.append(view)
        if control_install_fails:
            raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "cannot edit")

    message = SimpleNamespace(id=405, pin=AsyncMock(), edit=install_controls)
    channel = SimpleNamespace(id=304, mention="<#304>", send=AsyncMock(return_value=message), delete=AsyncMock())
    category = SimpleNamespace(name="客服單")
    guild = SimpleNamespace(
        id=101, categories=[category], default_role=object(), me=object(),
        create_text_channel=AsyncMock(return_value=channel),
    )
    user = Mock(id=203, mention="<@203>")
    user.name = "member"
    interaction = SimpleNamespace(
        guild=guild, user=user, response=SimpleNamespace(defer=AsyncMock()),
        edit_original_response=AsyncMock(),
    )
    view = TicketOpenButton(None, "Support", guild.id)

    await view.open_ticket.callback(interaction)

    expected = {"101": {"tickets": [
        {"channel_id": 304, "message_id": 405, "user_id": 203, "reason": "Support", "active": True},
    ], "panels": []}}
    assert states_when_installing_controls == [expected]
    assert [button.custom_id for button in installed_views[0].children] == [
        "ticket_cmd:close", "ticket_cmd:delete", "ticket_cmd:transcript",
    ]
    if control_install_fails:
        assert await get_all_data() == {}
        assert TicketStore.get_ticket_owner_id(guild.id, channel.id) is None
        channel.delete.assert_awaited_once()
        reply = i18n.get_text("messages.ticket_channel_create_failed", guild.id)
    else:
        assert await get_all_data() == expected
        assert TicketStore.get_ticket_owner_id(guild.id, channel.id) == user.id
        channel.delete.assert_not_awaited()
        reply = i18n.get_text("messages.ticket_created_msg", guild.id, channel=channel.mention)
    interaction.edit_original_response.assert_awaited_once_with(content=reply)


@pytest.mark.parametrize("action", ["close", "delete"])
@pytest.mark.parametrize("is_admin", [False, True])
async def test_ticket_close_and_delete_require_an_administrator(
    bot_database: Path, monkeypatch: pytest.MonkeyPatch, action: str, is_admin: bool,
) -> None:
    monkeypatch.setattr(TicketStore, "data", {})
    owner = SimpleNamespace(id=203, guild_permissions=discord.Permissions(administrator=False))
    admin = SimpleNamespace(id=204, guild_permissions=discord.Permissions(administrator=True))
    channel = SimpleNamespace(id=304, set_permissions=AsyncMock(), delete=AsyncMock())
    guild = SimpleNamespace(id=101, get_member={owner.id: owner}.get)
    await TicketStore.add_ticket(guild.id, {
        "channel_id": channel.id, "message_id": 405, "user_id": owner.id, "reason": "Support", "active": True,
    })
    original = await get_all_data()
    interaction = SimpleNamespace(
        guild=guild, user=admin if is_admin else owner, channel=channel,
        response=SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()), message=SimpleNamespace(edit=AsyncMock()),
    )
    view = TicketControlView(guild.id)
    button = next(item for item in view.children if item.custom_id == f"ticket_cmd:{action}")

    await button.callback(interaction)

    if not is_admin:
        assert await get_all_data() == original
        channel.set_permissions.assert_not_awaited()
        channel.delete.assert_not_awaited()
        interaction.response.send_message.assert_awaited_once_with(
            i18n.get_text(f"messages.ticket_admin_only_{action}", guild.id), ephemeral=True,
        )
    elif action == "close":
        assert await get_all_data() == {}
        channel.set_permissions.assert_awaited_once_with(owner, send_messages=False)
        channel.delete.assert_not_awaited()
        assert button.disabled
        interaction.followup.send.assert_awaited_once_with(i18n.get_text("messages.ticket_closed", guild.id))
    else:
        assert await get_all_data() == {}
        channel.delete.assert_awaited_once()
        channel.set_permissions.assert_not_awaited()
        interaction.response.send_message.assert_awaited_once_with(
            i18n.get_text("messages.ticket_deleting", guild.id), ephemeral=True,
        )

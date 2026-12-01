from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord

from features.tickets.cog import TicketOpenButton
from features.tickets.repository import get_all_data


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

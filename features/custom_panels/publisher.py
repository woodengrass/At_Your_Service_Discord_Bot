import asyncio
import logging
from contextlib import suppress

import discord

from core.compensations import Compensations
from features.custom_panels.service import CustomPanelStore
from features.custom_panels.views import CustomPanelView

logger = logging.getLogger(__name__)


async def publish_panel(
    channel: discord.TextChannel, guild_id: int, buttons: dict, embed: discord.Embed
) -> discord.Message:
    async def delete_unpublished_message() -> None:
        with suppress(discord.NotFound):
            await message.delete()

    undo = Compensations(logger)
    try:
        config = {"guild_id": guild_id, "channel_id": channel.id, "buttons": buttons.copy()}
        view = CustomPanelView(config)
        message = await channel.send(embed=embed)
        undo.defer(f"清理未完成的自訂面板訊息失敗（訊息 ID={message.id}）", delete_unpublished_message)
        config["message_id"] = message.id
        # The write can commit even if its waiter is cancelled.
        undo.defer("清理未完成的自訂面板記錄失敗", CustomPanelStore.remove_panel, message.id)
        await CustomPanelStore.set_panel(message.id, config)
        # Editing with a view also registers it for this message in discord.py.
        undo.defer("停止未完成的自訂面板失敗", view.stop)
        await message.edit(view=view)
    except (Exception, asyncio.CancelledError):
        logger.exception("發布自訂面板失敗（頻道 ID=%s）", channel.id)
        await undo.rollback()
        raise
    return message

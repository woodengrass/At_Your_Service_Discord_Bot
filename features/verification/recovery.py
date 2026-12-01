import logging

import discord
from discord.ext import commands

from core.compensations import Compensations
from features.verification.repository import (
    delete_guild_entries,
    get_review_creations,
    get_stale_review_channels,
    reset_flagged_entry_by_channel,
    reset_review_creation,
)

logger = logging.getLogger(__name__)


async def cleanup_stale_review_channels(bot: commands.Bot) -> None:
    """
    定期檢查並重置指向已失效審核頻道的驗證紀錄。
    保險機制：正常情況下頻道刪除時 on_guild_channel_delete 就會即時同步，
    這裡是防止漏接事件（例如機器人當下離線）時的後備清理。
    """
    stale_review_count = 0
    for guild_id, review_channel_id in await get_stale_review_channels():
        if bot.get_channel(review_channel_id):
            continue
        if await reset_flagged_entry_by_channel(guild_id, review_channel_id):
            stale_review_count += 1

    if stale_review_count:
        print(f"[背景任務] 已重置 {stale_review_count} 筆指向失效審核頻道的驗證紀錄。")

async def cleanup_guild_entries(guild_id: int) -> None:
    """
    機器人被移出伺服器時，清除該伺服器所有的驗證紀錄。

    Args:
        guild_id: 被移出的伺服器 ID
    """
    deleted_verifications = await delete_guild_entries(guild_id)
    if deleted_verifications:
        print(f"[資訊] 已移出伺服器 {guild_id}，清除 {deleted_verifications} 筆驗證紀錄。")

async def _recover_incomplete_review_creations(bot: commands.Bot) -> None:
    """
    Bot 啟動時清理前次程序中斷所留下的建立中審核頻道，並回復驗證紀錄。
    """
    for guild_id, user_id, channel_id in await get_review_creations():
        undo = Compensations(logger)
        undo.defer("回復中斷的驗證審核狀態失敗", reset_review_creation, guild_id, user_id)
        review_channel = bot.get_channel(channel_id) if channel_id else None
        if isinstance(review_channel, discord.TextChannel):
            undo.defer("清理中斷的驗證審核頻道失敗", review_channel.delete)
        await undo.rollback()

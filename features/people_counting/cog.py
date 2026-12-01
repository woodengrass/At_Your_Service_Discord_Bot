import asyncio
import logging

from discord.ext import commands, tasks

from core.config import CONFIG
from core.guild_setting_definitions import PEOPLE_COUNTING_CHANNEL_ID, PEOPLE_COUNTING_LAST_COUNT
from core.guild_settings import GuildSettings
from core.i18n import i18n

logger = logging.getLogger(__name__)

INTERVAL = CONFIG.get("people_counting", {}).get("update_interval_minutes", 10)
EDIT_STAGGER_SECONDS = 1


class PeopleCounting(commands.Cog):
    """
    定期更新各伺服器的人數統計頻道名稱。
    """

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.count_update_task.start()

    def cog_unload(self) -> None:
        """
        卸載 Cog 時停止人數更新背景任務。
        """
        self.count_update_task.cancel()

    @tasks.loop(minutes=INTERVAL)
    async def count_update_task(self) -> None:
        """
        巡覽所有伺服器設定，將已設定人數統計頻道的名稱更新為目前成員數。
        """
        for guild_id in GuildSettings.guild_ids():
            channel_id = GuildSettings.get(guild_id, PEOPLE_COUNTING_CHANNEL_ID)
            if not channel_id:
                continue

            try:
                guild = self.bot.get_guild(guild_id)
                if not guild:
                    continue
                channel = guild.get_channel(channel_id)
                if not channel:
                    continue
                member_count = guild.member_count
                new_name = i18n.get_text("messages.count_channel_name", guild_id, count=member_count)
                if channel.name != new_name:
                    await channel.edit(name=new_name)
                    await GuildSettings.set(guild_id, PEOPLE_COUNTING_LAST_COUNT, member_count)
                    print(f"[資訊] 更新人數計算 {guild.name}：{member_count}")
                    # 分散每個伺服器的改名請求，避免同一瞬間集中打 Discord API
                    await asyncio.sleep(EDIT_STAGGER_SECONDS)

            except Exception as e:
                logger.error(f"伺服器 {guild_id} 人數計算更新失敗：{e}", exc_info=True)

    @count_update_task.before_loop
    async def before_count_update(self) -> None:
        """
        等待機器人完成登入後再開始執行人數更新任務。
        """
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(PeopleCounting(bot))

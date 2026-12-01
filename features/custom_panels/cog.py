import logging

import discord
from discord import app_commands
from discord.app_commands import locale_str
from discord.ext import commands

from features.custom_panels.button_actions import handle_panel_click
from features.custom_panels.form_review import _resolve_guild_channel as _resolve_guild_channel
from features.custom_panels.form_review import handle_review_interaction, submit_form_log
from features.custom_panels.panel import CustomPanelEditorView
from features.custom_panels.service import CustomPanelStore, PanelActions, panel_actions
from features.custom_panels.views import CustomPanelView

logger = logging.getLogger(__name__)


class CustomPanelSystem(commands.Cog):
    """
    處理自訂面板按鈕點擊、表單提交與身分組審核流程的核心邏輯。
    """

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.actions = PanelActions(handle_panel_click, submit_form_log)

    async def cog_load(self) -> None:
        """
        Cog 載入時向 core.lifecycle 註冊定期清理函式，並註冊既有自訂面板的持久化 View。
        此時尚未連上 Discord 閘道，但 add_view() 不需要即時的 guild/channel 快取，
        且 CustomPanelStore 的快取已在 bot.py 的 setup_hook() 載入完成，可以安全註冊。
        """
        from core import lifecycle
        lifecycle.register_cleanup_handler(self._cleanup_stale_panels)
        panel_actions[self.bot] = self.actions
        self._register_persistent_views()

    def cog_unload(self) -> None:
        panel_actions.pop(self.bot, None)

    def _register_persistent_views(self) -> None:
        """
        將既有自訂面板重新註冊為持久化 View，確保機器人重啟後按鈕仍可互動。
        """
        panel_data = CustomPanelStore.data
        registered_count = 0
        all_custom_panels = panel_data.get("panels", {})

        for message_id, panel_config in all_custom_panels.items():
            try:
                view = CustomPanelView(panel_config)
                self.bot.add_view(view)
                registered_count += 1
            except Exception as e:
                logger.error(f"註冊 CustomPanel {message_id} 失敗：{e}", exc_info=True)

        print(f"[資訊] 已註冊 {registered_count} 個自訂面板的持久化視圖。")

    async def _cleanup_stale_panels(self) -> None:
        """
        定期檢查並清除已失效的自訂面板紀錄（例如頻道或訊息已被刪除）。
        """
        panel_data = CustomPanelStore.data
        panel_changed = False
        all_custom_panels = panel_data.get("panels", {})

        for message_id_str in list(all_custom_panels.keys()):
            panel_config = all_custom_panels[message_id_str]
            channel_id = panel_config.get("channel_id")
            channel = self.bot.get_channel(channel_id)

            if not channel:
                panel_changed = await CustomPanelStore.remove_panel(int(message_id_str)) or panel_changed
                continue

            try:
                await channel.fetch_message(int(message_id_str))
            except discord.NotFound:
                panel_changed = await CustomPanelStore.remove_panel(int(message_id_str)) or panel_changed
            except (discord.Forbidden, discord.HTTPException) as e:
                logger.warning(f"檢查 Custom Panel 訊息時發生網路問題，先保留：{e}")

        if panel_changed:
            print("[背景任務] 已清理無效的 Custom Panel 紀錄。")

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction) -> None:
        await handle_review_interaction(interaction)

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent) -> None:
        """
        當自訂面板訊息被刪除時，同步移除資料庫紀錄。

        Args:
            payload: 原始訊息刪除事件資料
        """
        if not payload.guild_id:
            return
        if await CustomPanelStore.remove_panel(payload.message_id):
            print(f"[資訊] Custom Panel 已從資料庫移除（訊息 ID：{payload.message_id}）")


class CustomPanelCommands(commands.Cog):
    """提供自訂互動面板編輯入口。"""

    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.command(name="custom_panel", description=locale_str("custom_panel"))
    async def custom_panel(self, interaction: discord.Interaction) -> None:
        """顯示自訂面板編輯器。"""
        view = CustomPanelEditorView(interaction)
        await interaction.response.send_message(embed=view.current_embed, view=view, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(CustomPanelSystem(bot))
    await bot.add_cog(CustomPanelCommands())

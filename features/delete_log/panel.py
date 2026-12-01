import logging

import discord

from core.guild_setting_definitions import DELETE_LOG_ENABLED
from core.i18n import i18n
from core.ui_constants import PANEL_TIMEOUT_SECONDS
from core.ui_setting_toggle import SettingToggleButton, TogglePanelUpdate

logger = logging.getLogger(__name__)


class DeleteLogToggleView(discord.ui.View):
    """
    刪除訊息日誌功能的開啟/關閉切換按鈕。
    """

    def __init__(self, guild_id: int, parent_view: discord.ui.View) -> None:
        super().__init__(timeout=PANEL_TIMEOUT_SECONDS)
        self.parent_view = parent_view
        self.add_item(SettingToggleButton(
            guild_id,
            DELETE_LOG_ENABLED,
            "ui.toggle_delete_log",
            panel_update=self._parent_panel_update,
            confirmation_key="messages.toggle_log",
            confirmation_on_key="messages.status_enabled",
            confirmation_off_key="messages.status_disabled",
        ))
        back_button = discord.ui.Button(
            label=i18n.get_text("ui.back", guild_id),
            style=discord.ButtonStyle.secondary,
        )
        back_button.callback = self.back_to_main
        self.add_item(back_button)

    def _parent_panel_update(self, _interaction: discord.Interaction) -> TogglePanelUpdate:
        return {"view": self.parent_view, "embed": self.parent_view.get_embed()}

    async def back_to_main(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(**self._parent_panel_update(interaction))

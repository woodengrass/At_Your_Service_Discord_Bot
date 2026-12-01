import discord

from core.guild_setting_definitions import ANTI_RAID_ENABLED
from core.i18n import i18n
from core.ui_constants import PANEL_TIMEOUT_SECONDS
from core.ui_navigation import BackCallback
from core.ui_setting_toggle import SettingToggleButton, TogglePanelUpdate


class AntiRaidToggleView(discord.ui.View):
    """
    防炸群偵測功能的開關視圖。
    """

    def __init__(self, guild_id: int, on_back: BackCallback) -> None:
        super().__init__(timeout=PANEL_TIMEOUT_SECONDS)
        self.guild_id = guild_id
        self.on_back = on_back
        self.update_button()

    def update_button(self, _interaction: discord.Interaction | None = None) -> TogglePanelUpdate:
        """
        依目前設定重建切換按鈕。
        """
        self.clear_items()
        self.add_item(SettingToggleButton(
            self.guild_id, ANTI_RAID_ENABLED, "ui.anti_raid_enable", panel_update=self.update_button,
        ))
        back_button = discord.ui.Button(
            label=i18n.get_text("ui.back", self.guild_id),
            style=discord.ButtonStyle.secondary,
        )
        back_button.callback = self.back_to_main
        self.add_item(back_button)
        return {"view": self}

    async def back_to_main(self, interaction: discord.Interaction) -> None:
        await self.on_back(interaction)


# ==============================================================================
#  二級選單 (Sub-Menus)
# ==============================================================================

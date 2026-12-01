import discord

from core.guild_setting_definitions import LINK_CHECKER_ENABLED, LINK_CHECKER_IMAGE_HASH, LINK_CHECKER_QR_CODE
from core.i18n import i18n
from core.ui_constants import PANEL_TIMEOUT_SECONDS
from core.ui_navigation import BackCallback
from core.ui_setting_toggle import SettingToggleButton, TogglePanelUpdate


class LinkCheckerToggleView(discord.ui.View):
    """
    連結安全檢查功能的開關儀表板，可分別切換總開關、QR code 網址檢查與詐騙圖片比對。
    """

    def __init__(self, guild_id: int, on_back: BackCallback) -> None:
        super().__init__(timeout=PANEL_TIMEOUT_SECONDS)
        self.guild_id = guild_id
        self.on_back = on_back
        self.update_buttons()

    def update_buttons(self, _interaction: discord.Interaction | None = None) -> TogglePanelUpdate:
        """
        依目前設定重建三個切換按鈕。
        """
        self.clear_items()
        for custom_id, setting, label_key in (
            ("master", LINK_CHECKER_ENABLED, "ui.link_checker_enable"),
            ("qr_code", LINK_CHECKER_QR_CODE, "ui.link_checker_qr"),
            ("image_hash", LINK_CHECKER_IMAGE_HASH, "ui.link_checker_image_hash"),
        ):
            self.add_item(SettingToggleButton(
                self.guild_id, setting, label_key, custom_id=custom_id, panel_update=self.update_buttons,
            ))
        self._add_back_button()
        return {"view": self}

    def _add_back_button(self) -> None:
        back_button = discord.ui.Button(
            label=i18n.get_text("ui.back", self.guild_id),
            style=discord.ButtonStyle.secondary,
        )
        back_button.callback = self.back_to_main
        self.add_item(back_button)

    async def back_to_main(self, interaction: discord.Interaction) -> None:
        await self.on_back(interaction)

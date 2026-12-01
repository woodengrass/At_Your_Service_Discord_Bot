import discord

from core.guild_setting_definitions import LINK_CHECKER_ENABLED, LINK_CHECKER_IMAGE_HASH, LINK_CHECKER_QR_CODE, Setting
from core.guild_settings import GuildSettings
from core.i18n import i18n
from core.ui_constants import PANEL_TIMEOUT_SECONDS
from core.ui_navigation import BackCallback


class LinkCheckerToggleView(discord.ui.View):
    """
    連結安全檢查功能的開關儀表板，可分別切換總開關、QR code 網址檢查與詐騙圖片比對。
    """

    def __init__(self, guild_id: int, on_back: BackCallback) -> None:
        super().__init__(timeout=PANEL_TIMEOUT_SECONDS)
        self.guild_id = guild_id
        self.on_back = on_back
        self.update_buttons()

    def update_buttons(self) -> None:
        """
        依目前設定重建三個切換按鈕。
        """
        self.clear_items()
        self.add_item(self._create_toggle_button("master", LINK_CHECKER_ENABLED, "ui.link_checker_enable"))
        self.add_item(self._create_toggle_button("qr_code", LINK_CHECKER_QR_CODE, "ui.link_checker_qr"))
        self.add_item(self._create_toggle_button("image_hash", LINK_CHECKER_IMAGE_HASH, "ui.link_checker_image_hash"))
        self._add_back_button()

    def _create_toggle_button(self, custom_id: str, setting: Setting[bool], label_key: str) -> discord.ui.Button:
        current_state = GuildSettings.get(self.guild_id, setting)
        style = discord.ButtonStyle.success if current_state else discord.ButtonStyle.danger
        state_text = i18n.get_text("ui.state_on" if current_state else "ui.state_off", self.guild_id)

        label = f"{i18n.get_text(label_key, self.guild_id)}: {state_text}"
        button = discord.ui.Button(label=label, style=style, custom_id=custom_id)

        async def callback(interaction: discord.Interaction) -> None:
            new_state = not current_state
            await GuildSettings.set(self.guild_id, setting, new_state)
            self.update_buttons()
            await interaction.response.edit_message(view=self)
            feature = i18n.get_text(label_key, self.guild_id)
            status = i18n.get_text("ui.state_on" if new_state else "ui.state_off", self.guild_id)
            await interaction.followup.send(
                i18n.get_text("messages.setting_status_updated", self.guild_id, feature=feature, status=status),
                ephemeral=True,
            )

        button.callback = callback
        return button

    def _add_back_button(self) -> None:
        back_button = discord.ui.Button(
            label=i18n.get_text("ui.back", self.guild_id),
            style=discord.ButtonStyle.secondary,
        )
        back_button.callback = self.back_to_main
        self.add_item(back_button)

    async def back_to_main(self, interaction: discord.Interaction) -> None:
        await self.on_back(interaction)

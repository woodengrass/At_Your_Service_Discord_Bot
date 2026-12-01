import discord
from discord.ui import Button, Modal, TextInput, View

from core.i18n import i18n
from features.custom_panels.service import panel_actions


class PanelInputModal(Modal):
    """收集自訂面板表單的內容。"""

    def __init__(self, title: str, label: str, guild_id: int, button_config: dict) -> None:
        super().__init__(title=title[:45])
        self.guild_id = guild_id
        self.button_config = button_config
        self.input_text = TextInput(
            label=label[:45],
            style=discord.TextStyle.paragraph,
            required=True,
            max_length=1000
        )
        self.add_item(self.input_text)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        actions = panel_actions.get(interaction.client)
        if actions:
            await actions.submit(interaction, self.button_config, self.input_text.value)
        else:
            error_message = i18n.get_text("messages.error_cog_not_loaded", self.guild_id)
            await interaction.followup.send(error_message, ephemeral=True)


class PanelButton(Button):
    """依已發布的設定處理按鈕點擊。"""

    def __init__(self, button_id: str, button_config: dict, guild_id: int) -> None:
        style_map = {"blue": discord.ButtonStyle.blurple, "gray": discord.ButtonStyle.gray,
                     "green": discord.ButtonStyle.green, "red": discord.ButtonStyle.red}
        super().__init__(
            style=style_map.get(button_config.get("style"), discord.ButtonStyle.gray),
            label=button_config.get("label", i18n.get_text("messages.custom_panel_default_button", guild_id)),
            custom_id=button_id
        )
        self.config = button_config
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction) -> None:
        actions = panel_actions.get(interaction.client)
        if actions:
            await actions.click(interaction, self.config)
        else:
            error_message = i18n.get_text("messages.error_cog_not_loaded", self.guild_id)
            await interaction.response.send_message(error_message, ephemeral=True)


class CustomPanelView(View):
    """依設定動態建立已發布的持久化面板。"""

    def __init__(self, panel_config: dict) -> None:
        super().__init__(timeout=None)
        self.guild_id = panel_config.get("guild_id")
        for button_uuid, button_data in panel_config.get("buttons", {}).items():
            self.add_item(PanelButton(button_uuid, button_data, self.guild_id))


class VerifyControlView(View):
    """
    身分組審核用的通過/拒絕按鈕 View，將使用者、身分組與通知頻道資訊編碼於 custom_id 中。
    """

    def __init__(
        self,
        guild_id: int,
        user_id: int,
        role_id: int | None,
        notify_channel_id: int | None = None
    ) -> None:
        super().__init__(timeout=None)

        # 安全轉型
        safe_user_id = int(user_id)
        safe_role_id = int(role_id) if role_id else 0
        safe_notify_channel_id = int(notify_channel_id) if notify_channel_id else 0

        self.add_item(Button(
            style=discord.ButtonStyle.green,
            label=i18n.get_text("ui.approve", guild_id),
            custom_id=f"v:ok:{safe_user_id}:{safe_role_id}:{safe_notify_channel_id}"
        ))

        self.add_item(Button(
            style=discord.ButtonStyle.red,
            label=i18n.get_text("ui.deny", guild_id),
            custom_id=f"v:no:{safe_user_id}:{safe_role_id}:{safe_notify_channel_id}"
        ))


# ==============================================================================
#  Cog: 系統核心邏輯
# ==============================================================================

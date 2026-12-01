import discord
from discord.ui import Button, View

from core.i18n import i18n
from core.ui_constants import PANEL_TIMEOUT_SECONDS
from features.custom_panels.editor_views import ButtonTypeView, PanelEmbedModal, PanelPublishView
from features.custom_panels.editor_views import PanelPublishSelect as PanelPublishSelect


class CustomPanelEditorView(View):
    """
    自訂面板編輯器的主視圖，統籌 Embed 編輯、按鈕新增與面板發布流程。
    """

    def __init__(self, interaction: discord.Interaction) -> None:
        super().__init__(timeout=PANEL_TIMEOUT_SECONDS)
        self.guild_id = interaction.guild.id
        self.buttons_data: dict = {}
        self.current_embed = discord.Embed(
            title=i18n.get_text("messages.default_panel_title", self.guild_id),
            description=i18n.get_text("messages.default_panel_desc", self.guild_id),
            color=discord.Color.blue()
        )
        self._init_ui_buttons()

    def _init_ui_buttons(self) -> None:
        """
        建立編輯器主畫面的三個功能按鈕：編輯內容、新增按鈕、發布面板。
        """
        guild_id = self.guild_id
        edit_embed_button = Button(label=i18n.get_text("ui.edit_embed", guild_id), style=discord.ButtonStyle.primary)
        edit_embed_button.callback = self.edit_embed_callback
        add_button_button = Button(label=i18n.get_text("ui.add_button", guild_id), style=discord.ButtonStyle.success)
        add_button_button.callback = self.add_button_callback
        publish_button = Button(label=i18n.get_text("ui.publish", guild_id), style=discord.ButtonStyle.success)
        publish_button.callback = self.publish_callback
        self.add_item(edit_embed_button)
        self.add_item(add_button_button)
        self.add_item(publish_button)

    async def update_preview(self, interaction: discord.Interaction, is_followup: bool = False) -> None:
        """
        重建預覽並切換回主介面。

        Args:
            interaction: 觸發更新的互動物件
            is_followup: 若為 True，代表 interaction 已被回覆過，改用編輯訊息的方式更新
        """
        self.clear_items()
        self._init_ui_buttons()

        for button_config in self.buttons_data.values():
            style_map = {"blue": discord.ButtonStyle.primary, "green": discord.ButtonStyle.success,
                         "red": discord.ButtonStyle.danger, "gray": discord.ButtonStyle.secondary}
            preview_button = Button(
                label=button_config.get("label"),
                style=style_map.get(button_config.get("style"), discord.ButtonStyle.secondary),
                disabled=True
            )
            self.add_item(preview_button)

        if is_followup:
            # 如果 interaction 已經被回覆過 (例如從 Publish 回來)，用 edit
            await interaction.message.edit(content=None, embed=self.current_embed, view=self)
        else:
            # 這是標準路徑：取代當前的設定介面，變回主面板
            await interaction.response.edit_message(content=None, embed=self.current_embed, view=self)

    async def edit_embed_callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(PanelEmbedModal(self))

    async def add_button_callback(self, interaction: discord.Interaction) -> None:
        if len(self.buttons_data) >= 20:
            error_message = i18n.get_text("messages.error_max_buttons", self.guild_id)
            await interaction.response.send_message(error_message, ephemeral=True)
            return

        # 進入設定模式：隱藏 Embed，顯示設定 View
        prompt_message = i18n.get_text("messages.select_button_type_prompt", self.guild_id)
        await interaction.response.edit_message(content=prompt_message, embed=None, view=ButtonTypeView(self))

    async def publish_callback(self, interaction: discord.Interaction) -> None:
        # 進入發布模式
        prompt_message = i18n.get_text("messages.select_publish_channel_prompt", self.guild_id)
        await interaction.response.edit_message(content=prompt_message, embed=None, view=PanelPublishView(self))

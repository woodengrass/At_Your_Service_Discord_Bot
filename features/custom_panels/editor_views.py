import logging
import uuid
from typing import Protocol

import discord
from discord.ui import Button, ChannelSelect, Modal, RoleSelect, Select, TextInput, View

from core.i18n import i18n
from core.ui_constants import MODAL_TITLE_MAX_LENGTH, PANEL_TIMEOUT_SECONDS, TEXT_INPUT_LABEL_MAX_LENGTH, truncate_text
from features.custom_panels.publisher import publish_panel

logger = logging.getLogger(__name__)


class PanelEditor(Protocol):
    guild_id: int
    current_embed: discord.Embed
    buttons_data: dict

    async def update_preview(self, interaction: discord.Interaction, is_followup: bool = False) -> None: ...


# ==============================================================================
#  STEP 4: 發布面板 (Publish)
# ==============================================================================
class PanelPublishSelect(ChannelSelect):
    """
    選擇要發布自訂面板的頻道。
    """

    def __init__(self, editor_view: PanelEditor) -> None:
        self.editor_view = editor_view
        super().__init__(
            placeholder=i18n.get_text("ui.select_publish_channel", editor_view.guild_id),
            channel_types=[discord.ChannelType.text, discord.ChannelType.news],
            min_values=1, max_values=1
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)

        guild_id = self.editor_view.guild_id
        raw_channel = self.values[0]
        channel = interaction.guild.get_channel(raw_channel.id)
        if not channel:
            try:
                channel = await interaction.guild.fetch_channel(raw_channel.id)
            except (discord.Forbidden, discord.HTTPException, discord.NotFound):
                logger.exception("Failed to fetch custom panel publish channel %s", raw_channel.id)
                error_message = i18n.get_text("messages.error_channel_not_found", guild_id)
                await interaction.followup.send(error_message, ephemeral=True)
                return

        try:
            message = await publish_panel(
                channel, guild_id, self.editor_view.buttons_data, self.editor_view.current_embed
            )
        except Exception:
            await interaction.followup.send(i18n.get_text("messages.error_unknown", guild_id), ephemeral=True)
            return

        published_message = i18n.get_text("messages.panel_published", guild_id, channel=channel.mention)
        try:
            await self.editor_view.update_preview(interaction, is_followup=True)
        except Exception:
            logger.exception("已發布自訂面板，但無法重新整理預覽（訊息 ID=%s）", message.id)
            error_message = i18n.get_text("messages.error_unknown", guild_id)
            published_message = f"{published_message}\n{error_message}"
        await interaction.followup.send(published_message, ephemeral=True)


class PanelPublishView(View):
    """
    發布面板的頻道選擇視圖，包含取消按鈕。
    """

    def __init__(self, editor_view: PanelEditor) -> None:
        super().__init__(timeout=PANEL_TIMEOUT_SECONDS)
        self.add_item(PanelPublishSelect(editor_view))
        self.editor_view = editor_view

        for item in self.children:
            if isinstance(item, discord.ui.Button):
                item.label = i18n.get_text("ui.back", editor_view.guild_id)

    @discord.ui.button(label=None, style=discord.ButtonStyle.secondary, row=1)
    async def cancel_callback(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        # 取消發布，回到主面板
        await self.editor_view.update_preview(interaction)


# ==============================================================================
#  STEP 3: 按鈕詳細設定 (Modal)
# ==============================================================================
class ButtonConfigModal(Modal):
    """
    按鈕細節設定表單，依按鈕類型顯示對應欄位（隱藏訊息內容 / 表單標題與提示）。
    """

    def __init__(self, editor_view: PanelEditor, button_type: int, temp_data: dict) -> None:
        super().__init__(title=truncate_text(
            i18n.get_text("ui.modal_button_config_title", editor_view.guild_id), MODAL_TITLE_MAX_LENGTH
        ))
        self.editor_view = editor_view
        self.button_type = button_type
        self.temp_data = temp_data
        guild_id = editor_view.guild_id

        self.label_input = TextInput(
            label=truncate_text(i18n.get_text("ui.input_btn_label", guild_id), TEXT_INPUT_LABEL_MAX_LENGTH),
            max_length=80,
        )
        self.style_input = TextInput(
            label=truncate_text(i18n.get_text("ui.input_btn_style", guild_id), TEXT_INPUT_LABEL_MAX_LENGTH),
            placeholder=i18n.get_text("ui.button_style", guild_id),
            required=False
        )
        self.add_item(self.label_input)
        self.add_item(self.style_input)

        if button_type == 2:
            self.content_input = TextInput(label=truncate_text(
                i18n.get_text("ui.input_hidden_content", guild_id), TEXT_INPUT_LABEL_MAX_LENGTH),
                                           style=discord.TextStyle.paragraph)
            self.add_item(self.content_input)
        elif button_type in [3, 4]:
            self.modal_title_input = TextInput(
                label=truncate_text(i18n.get_text("ui.input_modal_title", guild_id), TEXT_INPUT_LABEL_MAX_LENGTH),
                placeholder=i18n.get_text("ui.form_title", guild_id)
            )
            self.input_label_input = TextInput(
                label=truncate_text(i18n.get_text("ui.input_input_label", guild_id), TEXT_INPUT_LABEL_MAX_LENGTH),
                placeholder=i18n.get_text("ui.input_hint", guild_id)
            )
            self.add_item(self.modal_title_input)
            self.add_item(self.input_label_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        button_uuid = f"btn_{uuid.uuid4().hex[:8]}"
        config = {
            "type": self.button_type,
            "label": self.label_input.value,
            "style": self.style_input.value.lower() if self.style_input.value else "gray",
            **self.temp_data
        }
        if self.button_type == 2:
            config["content"] = self.content_input.value
        elif self.button_type in [3, 4]:
            config["modal_title"] = self.modal_title_input.value
            config["input_label"] = self.input_label_input.value

        self.editor_view.buttons_data[button_uuid] = config

        # 提交後，直接更新原訊息為主面板 (自動更新預覽)
        await self.editor_view.update_preview(interaction)


# ==============================================================================
#  STEP 2: 選擇依賴項 (Role/Channel)
# ==============================================================================
class ButtonDependencyView(View):
    """
    依按鈕類型收集所需的身分組/頻道等依賴設定，完成後進入按鈕細節設定。
    """

    def __init__(self, editor_view: PanelEditor, button_type: int) -> None:
        super().__init__(timeout=PANEL_TIMEOUT_SECONDS)
        self.editor_view = editor_view
        self.button_type = button_type
        self.temp_data: dict = {}
        guild_id = editor_view.guild_id

        if button_type == 1:
            self.add_item(self._create_role_select(guild_id, "role_ids", "select_role", 5))
        elif button_type == 3:
            self.add_item(self._create_channel_select(guild_id, "log_channel_id", "select_log_channel"))
        elif button_type == 4:
            self.add_item(self._create_role_select(guild_id, "approve_role_id", "select_role"))
            self.add_item(self._create_channel_select(guild_id, "log_channel_id", "select_log_channel"))
            self.add_item(self._create_channel_select(guild_id, "notify_channel_id", "select_notify_channel"))

        self.add_item(Button(label=i18n.get_text("ui.next", guild_id), style=discord.ButtonStyle.primary,
                             row=4, custom_id="next_step"))
        self.add_item(Button(label=i18n.get_text("ui.cancel", guild_id), style=discord.ButtonStyle.secondary,
                             row=4, custom_id="cancel_step"))

        for child in self.children:
            if child.custom_id == "next_step":
                child.callback = self.go_next
            elif child.custom_id == "cancel_step":
                child.callback = self.go_cancel

    def _create_role_select(self, guild_id: int, key: str, label_key: str, max_values: int = 1) -> RoleSelect:
        """
        建立身分組選擇器，選擇結果會存入 temp_data。

        Args:
            guild_id: 伺服器 ID
            key: 存入 temp_data 的鍵值名稱
            label_key: 選單提示文字對應的 i18n 鍵值
            max_values: 最多可選擇的身分組數量

        Returns:
            設定好回呼的 RoleSelect 元件
        """
        select = RoleSelect(placeholder=i18n.get_text(f"ui.{label_key}", guild_id), min_values=1, max_values=max_values)

        async def callback(interaction: discord.Interaction) -> None:
            self.temp_data[key] = [role.id for role in select.values] if max_values > 1 else select.values[0].id
            await interaction.response.defer()

        select.callback = callback
        return select

    def _create_channel_select(self, guild_id: int, key: str, label_key: str) -> ChannelSelect:
        """
        建立頻道選擇器，選擇結果會存入 temp_data。

        Args:
            guild_id: 伺服器 ID
            key: 存入 temp_data 的鍵值名稱
            label_key: 選單提示文字對應的 i18n 鍵值

        Returns:
            設定好回呼的 ChannelSelect 元件
        """
        select = ChannelSelect(placeholder=i18n.get_text(f"ui.{label_key}", guild_id),
                               channel_types=[discord.ChannelType.text])

        async def callback(interaction: discord.Interaction) -> None:
            self.temp_data[key] = select.values[0].id
            await interaction.response.defer()

        select.callback = callback
        return select

    async def go_next(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(ButtonConfigModal(self.editor_view, self.button_type, self.temp_data))

    async def go_cancel(self, interaction: discord.Interaction) -> None:
        await self.editor_view.update_preview(interaction)


# ==============================================================================
#  STEP 1: 選擇按鈕類型
# ==============================================================================
class ButtonTypeSelect(Select):
    """
    按鈕類型選擇器（領取身分組 / 隱藏訊息 / 表單提交 / 審核申請）。
    """

    def __init__(self, editor_view: PanelEditor) -> None:
        self.editor_view = editor_view
        guild_id = editor_view.guild_id
        options = [
            discord.SelectOption(label=i18n.get_text("ui.button_role", guild_id), value="1"),
            discord.SelectOption(label=i18n.get_text("ui.button_hidden", guild_id), value="2"),
            discord.SelectOption(label=i18n.get_text("ui.button_form", guild_id), value="3"),
            discord.SelectOption(label=i18n.get_text("ui.button_verify", guild_id), value="4"),
        ]
        super().__init__(placeholder=i18n.get_text("ui.select_btn_type", guild_id), options=options)

    async def callback(self, interaction: discord.Interaction) -> None:
        button_type = int(self.values[0])
        if button_type == 2:
            await interaction.response.send_modal(ButtonConfigModal(self.editor_view, button_type, {}))
        else:
            view = ButtonDependencyView(self.editor_view, button_type)
            prompt_message = i18n.get_text("messages.configure_parameters_prompt", self.editor_view.guild_id)
            await interaction.response.edit_message(content=prompt_message, embed=None, view=view)


class ButtonTypeView(View):
    """
    按鈕類型選擇的視圖容器，包含取消按鈕。
    """

    def __init__(self, editor_view: PanelEditor) -> None:
        super().__init__(timeout=PANEL_TIMEOUT_SECONDS)
        self.add_item(ButtonTypeSelect(editor_view))
        self.editor_view = editor_view

        cancel_button = Button(
            label=i18n.get_text("ui.cancel", editor_view.guild_id),
            style=discord.ButtonStyle.secondary,
            row=1,
        )
        cancel_button.callback = self.cancel_op
        self.add_item(cancel_button)

    async def cancel_op(self, interaction: discord.Interaction) -> None:
        await self.editor_view.update_preview(interaction)


# ==============================================================================
#  STEP 0: 編輯 Embed (縮圖修正)
# ==============================================================================
class PanelEmbedModal(Modal):
    """
    編輯自訂面板 Embed 內容的表單（標題、內文、縮圖網址）。
    """

    def __init__(self, editor_view: PanelEditor) -> None:
        guild_id = editor_view.guild_id
        super().__init__(title=truncate_text(
            i18n.get_text("ui.modal_edit_content_title", guild_id), MODAL_TITLE_MAX_LENGTH
        ))
        self.editor_view = editor_view
        self.input_title = TextInput(label=truncate_text(
                                     i18n.get_text("ui.input_embed_title", guild_id), TEXT_INPUT_LABEL_MAX_LENGTH),
                                     default=editor_view.current_embed.title, required=False)
        self.input_desc = TextInput(label=truncate_text(
                                    i18n.get_text("ui.input_embed_desc", guild_id), TEXT_INPUT_LABEL_MAX_LENGTH),
                                    default=editor_view.current_embed.description, style=discord.TextStyle.paragraph,
                                    required=False)
        self.input_image = TextInput(
            label=truncate_text(i18n.get_text("ui.input_image_url", guild_id), TEXT_INPUT_LABEL_MAX_LENGTH),
            required=False,
            placeholder=i18n.get_text("ui.thumbnail_url", guild_id)
        )
        self.add_item(self.input_title)
        self.add_item(self.input_desc)
        self.add_item(self.input_image)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.editor_view.current_embed.title = self.input_title.value
        self.editor_view.current_embed.description = self.input_desc.value

        # 使用 set_thumbnail (小圖)
        if self.input_image.value:
            self.editor_view.current_embed.set_thumbnail(url=self.input_image.value)
        else:
            self.editor_view.current_embed.set_thumbnail(url=None)

        await self.editor_view.update_preview(interaction)


# ==============================================================================
#  MAIN: 面板編輯器主視圖
# ==============================================================================

import discord

from core.guild_setting_definitions import (
    ANTI_SPAM_ALLOWED_CHANNEL_IDS,
    ANTI_SPAM_ENABLED,
    ANTI_SPAM_MULTI_CHANNEL,
    ANTI_SPAM_SAME_CHANNEL,
    Setting,
)
from core.guild_settings import GuildSettings
from core.i18n import i18n
from core.ui_constants import PANEL_TIMEOUT_SECONDS
from core.ui_navigation import BackCallback


class AntiSpamAllowedChannelSelect(discord.ui.ChannelSelect):
    """
    防洗版允許頻道選擇器，用於設定不受洗版偵測約束的文字頻道。
    """

    def __init__(self, guild_id: int, parent_view: "AntiSpamToggleView") -> None:
        self.guild_id = guild_id
        self.parent_view = parent_view
        super().__init__(
            placeholder=i18n.get_text("ui.spam_allowed_channel_select", guild_id),
            min_values=1,
            max_values=25,
            channel_types=[discord.ChannelType.text],
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        channel_ids = tuple(channel.id for channel in self.values)
        await GuildSettings.set(self.guild_id, ANTI_SPAM_ALLOWED_CHANNEL_IDS, channel_ids)
        self.parent_view.update_buttons()
        await interaction.response.edit_message(
            content=None,
            embed=self.parent_view.get_embed(interaction.guild),
            view=self.parent_view,
        )
        await interaction.followup.send(
            i18n.get_text("messages.spam_allowed_channels_updated", self.guild_id, count=len(channel_ids)),
            ephemeral=True,
        )


class AntiSpamAllowedChannelView(discord.ui.View):
    """
    防洗版允許頻道管理視圖，提供頻道選擇、清空與返回主面板。
    """

    def __init__(self, guild_id: int, parent_view: "AntiSpamToggleView") -> None:
        super().__init__(timeout=PANEL_TIMEOUT_SECONDS)
        self.guild_id = guild_id
        self.parent_view = parent_view
        self.add_item(AntiSpamAllowedChannelSelect(guild_id, parent_view))
        self._add_clear_button()
        self._add_back_button()

    def _add_clear_button(self) -> None:
        clear_button = discord.ui.Button(
            label=i18n.get_text("ui.spam_allowed_channel_clear", self.guild_id),
            style=discord.ButtonStyle.danger,
        )
        clear_button.callback = self.clear_allowed_channels
        self.add_item(clear_button)

    def _add_back_button(self) -> None:
        back_button = discord.ui.Button(
            label=i18n.get_text("ui.back", self.guild_id),
            style=discord.ButtonStyle.secondary,
        )
        back_button.callback = self.back_to_dashboard
        self.add_item(back_button)

    async def clear_allowed_channels(self, interaction: discord.Interaction) -> None:
        """
        清空目前伺服器的防洗版允許頻道設定。
        """
        await GuildSettings.set(self.guild_id, ANTI_SPAM_ALLOWED_CHANNEL_IDS, ())
        self.parent_view.update_buttons()
        await interaction.response.edit_message(
            content=None,
            embed=self.parent_view.get_embed(interaction.guild),
            view=self.parent_view,
        )
        await interaction.followup.send(
            i18n.get_text("messages.spam_allowed_channels_cleared", self.guild_id),
            ephemeral=True,
        )

    async def back_to_dashboard(self, interaction: discord.Interaction) -> None:
        """
        返回防洗版主設定面板。
        """
        await interaction.response.edit_message(
            content=None,
            embed=self.parent_view.get_embed(interaction.guild),
            view=self.parent_view,
        )


class AntiSpamToggleView(discord.ui.View):
    """
    防洗版功能的開關儀表板，可切換偵測開關並管理允許頻道。
    """

    def __init__(self, guild_id: int, on_back: BackCallback) -> None:
        super().__init__(timeout=PANEL_TIMEOUT_SECONDS)
        self.guild_id = guild_id
        self.on_back = on_back
        self.update_buttons()

    def update_buttons(self) -> None:
        """
        依目前設定重建切換按鈕與允許頻道管理入口。
        """
        self.clear_items()
        self.add_item(self._create_toggle_button("master", ANTI_SPAM_ENABLED, "ui.spam_master"))
        self.add_item(self._create_toggle_button("multi", ANTI_SPAM_MULTI_CHANNEL, "ui.spam_multi"))
        self.add_item(self._create_toggle_button("single", ANTI_SPAM_SAME_CHANNEL, "ui.spam_single"))
        self._add_allowed_channel_button()
        self._add_back_button()

    def get_embed(self, guild: discord.Guild | None = None) -> discord.Embed:
        """
        建立防洗版設定面板 Embed，包含目前允許頻道狀態。

        Args:
            guild: 伺服器物件，用於解析頻道名稱

        Returns:
            discord.Embed，防洗版設定面板內容
        """
        allowed_text = self._format_allowed_channels(guild)
        description = (
            i18n.get_text("ui.spam_dashboard", self.guild_id)
            + "\n\n"
            + i18n.get_text("ui.spam_allowed_channel_current", self.guild_id, channels=allowed_text)
        )
        return discord.Embed(description=description, color=discord.Color.blue())

    def get_allowed_channel_embed(self, guild: discord.Guild | None = None) -> discord.Embed:
        """
        建立允許頻道管理面板 Embed。

        Args:
            guild: 伺服器物件，用於解析頻道名稱

        Returns:
            discord.Embed，允許頻道管理說明
        """
        allowed_text = self._format_allowed_channels(guild)
        description = i18n.get_text("ui.spam_allowed_channel_prompt", self.guild_id, channels=allowed_text)
        return discord.Embed(description=description, color=discord.Color.blue())

    def _format_allowed_channels(self, guild: discord.Guild | None) -> str:
        """
        將允許頻道 ID 轉成可讀的頻道列表文字。

        Args:
            guild: 伺服器物件，用於查詢頻道

        Returns:
            頻道列表文字；若未設定則回傳多語系空狀態文字
        """
        allowed_channel_ids = GuildSettings.get(self.guild_id, ANTI_SPAM_ALLOWED_CHANNEL_IDS)
        if not allowed_channel_ids:
            return i18n.get_text("ui.spam_allowed_channel_none", self.guild_id)

        channel_lines = []
        for channel_id in allowed_channel_ids:
            channel = guild.get_channel(channel_id) if guild else None
            channel_lines.append(channel.mention if channel else f"`{channel_id}`")
        return "\n".join(channel_lines)

    def _create_toggle_button(self, custom_id: str, setting: Setting[bool], label_key: str) -> discord.ui.Button:
        current_state = GuildSettings.get(self.guild_id, setting)
        style = discord.ButtonStyle.success if current_state else discord.ButtonStyle.danger
        state_key = "ui.state_on" if current_state else "ui.state_off"
        state_text = i18n.get_text(state_key, self.guild_id)

        label = f"{i18n.get_text(label_key, self.guild_id)}: {state_text}"
        button = discord.ui.Button(label=label, style=style, custom_id=custom_id)

        async def callback(interaction: discord.Interaction) -> None:
            new_state = not current_state
            await GuildSettings.set(self.guild_id, setting, new_state)
            self.update_buttons()
            await interaction.response.edit_message(embed=self.get_embed(interaction.guild), view=self)
            feature = i18n.get_text(label_key, self.guild_id)
            status = i18n.get_text("ui.state_on" if new_state else "ui.state_off", self.guild_id)
            await interaction.followup.send(
                i18n.get_text("messages.setting_status_updated", self.guild_id, feature=feature, status=status),
                ephemeral=True,
            )

        button.callback = callback
        return button

    def _add_allowed_channel_button(self) -> None:
        allowed_button = discord.ui.Button(
            label=i18n.get_text("ui.spam_allowed_channel_manage", self.guild_id),
            style=discord.ButtonStyle.primary,
        )
        allowed_button.callback = self.manage_allowed_channels
        self.add_item(allowed_button)

    def _add_back_button(self) -> None:
        back_button = discord.ui.Button(
            label=i18n.get_text("ui.back", self.guild_id),
            style=discord.ButtonStyle.secondary,
        )
        back_button.callback = self.back_to_main
        self.add_item(back_button)

    async def manage_allowed_channels(self, interaction: discord.Interaction) -> None:
        """
        開啟防洗版允許頻道管理面板。
        """
        await interaction.response.edit_message(
            content=None,
            embed=self.get_allowed_channel_embed(interaction.guild),
            view=AntiSpamAllowedChannelView(self.guild_id, self),
        )

    async def back_to_main(self, interaction: discord.Interaction) -> None:
        await self.on_back(interaction)

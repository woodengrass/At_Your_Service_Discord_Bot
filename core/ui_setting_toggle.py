from collections.abc import Callable
from typing import NotRequired, TypedDict

import discord

from core.guild_setting_definitions import Setting
from core.guild_settings import GuildSettings
from core.i18n import i18n


class TogglePanelUpdate(TypedDict):
    view: discord.ui.View
    embed: NotRequired[discord.Embed]


class SettingToggleButton(discord.ui.Button):
    """Flip one boolean guild setting, refresh the panel, and confirm the committed state."""

    def __init__(
        self,
        guild_id: int,
        setting: Setting[bool],
        label_key: str,
        *,
        panel_update: Callable[[discord.Interaction], TogglePanelUpdate],
        custom_id: str | None = None,
        confirmation_key: str = "messages.setting_status_updated",
        confirmation_on_key: str = "ui.state_on",
        confirmation_off_key: str = "ui.state_off",
    ) -> None:
        self.guild_id = guild_id
        self.setting = setting
        self.label_key = label_key
        self.panel_update = panel_update
        self.confirmation_key = confirmation_key
        self.confirmation_on_key = confirmation_on_key
        self.confirmation_off_key = confirmation_off_key

        enabled = GuildSettings.get(guild_id, setting)
        feature = i18n.get_text(label_key, guild_id)
        state = i18n.get_text("ui.state_on" if enabled else "ui.state_off", guild_id)
        super().__init__(
            label=f"{feature}: {state}",
            style=discord.ButtonStyle.success if enabled else discord.ButtonStyle.danger,
            custom_id=custom_id,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        enabled = await GuildSettings.toggle(self.guild_id, self.setting)
        await interaction.response.edit_message(**self.panel_update(interaction))

        status = i18n.get_text(
            self.confirmation_on_key if enabled else self.confirmation_off_key, self.guild_id,
        )
        message = i18n.get_text(
            self.confirmation_key,
            self.guild_id,
            feature=i18n.get_text(self.label_key, self.guild_id),
            status=status,
            state=status,
        )
        await interaction.followup.send(message, ephemeral=True)

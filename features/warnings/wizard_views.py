from typing import Protocol

import discord

from core.i18n import i18n
from core.ui_constants import PANEL_TIMEOUT_SECONDS
from features.warnings.schedule import _parse_schedule_days, _parse_schedule_time
from features.warnings.service import WarningStore
from features.warnings.wizard_state import WarningDraftStore, WarningSessionKey, WarningWizardSession


class WarningWizardParent(Protocol):
    def get_embed(self) -> discord.Embed: ...

    def refreshed(self) -> "WarningWizardParent": ...


class WarningTimeModal(discord.ui.Modal):
    """
    設定提醒排程時間（與每週/每月日期）的表單。
    """

    def __init__(
        self,
        guild_id: int,
        frequency_type: str,
        user_id: int,
        session_key: WarningSessionKey,
        parent_view: WarningWizardParent,
        draft_store: WarningDraftStore,
        *,
        session: WarningWizardSession | None = None,
    ) -> None:
        super().__init__(title=i18n.get_text("ui.modal_time_title", guild_id)[:45])
        self.guild_id = guild_id
        self.frequency_type = frequency_type
        self.user_id = user_id
        self.session_key = session_key
        self.parent_view = parent_view  # 最原始的 WarningSettingView
        self.draft_store = draft_store
        self.session = session or WarningWizardSession(draft_store, session_key)
        self.session.attach(self)

        # 預設值讀取 (如果是編輯模式)
        wip_data = self.session.defaults()
        schedule_config = wip_data.get("schedule", {})

        self.time_input = discord.ui.TextInput(
            label=i18n.get_text("ui.input_time_hhmm", guild_id)[:45],
            placeholder=i18n.get_text("ui.time_hhmm", guild_id),
            default=schedule_config.get("time", "12:00"),
            required=True, max_length=5
        )
        self.add_item(self.time_input)

        # 只有每週或每月才需要輸入日期
        if frequency_type in ["weekly", "monthly"]:
            default_days = ",".join(map(str, schedule_config.get("days", [])))
            self.days_input = discord.ui.TextInput(
                label=i18n.get_text("ui.input_time_days", guild_id)[:45],
                placeholder=i18n.get_text("ui.time_days", guild_id),
                default=default_days,
                required=True, max_length=50
            )
            self.add_item(self.days_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        wip_data = await self.session.draft_for(interaction, self)
        if wip_data is None:
            return

        schedule_time = _parse_schedule_time(self.time_input.value)
        if schedule_time is None:
            error_message = i18n.get_text("messages.error_invalid_time_format", self.guild_id)
            await interaction.response.send_message(error_message, ephemeral=True)
            return

        # 儲存排程
        days: list[int] = []
        if self.frequency_type in ["weekly", "monthly"]:
            parsed_days = _parse_schedule_days(self.days_input.value, self.frequency_type)
            if parsed_days is None:
                error_message = i18n.get_text("messages.error_invalid_days_format", self.guild_id)
                await interaction.response.send_message(error_message, ephemeral=True)
                return
            days = parsed_days

        wip_data["schedule"] = {
            "type": self.frequency_type,
            "time": schedule_time,
            "days": days
        }

        await WarningStore.save_draft(self.guild_id, wip_data)

        # 清除暫存
        self.session.finish(self)

        # 刷新主面板
        updated_view = self.parent_view.refreshed()
        await interaction.response.edit_message(content=None, embed=updated_view.get_embed(), view=updated_view)
        await interaction.followup.send(i18n.get_text("messages.warning_success_saved", self.guild_id), ephemeral=True)


class WarningWizardView(discord.ui.View):
    def __init__(
        self,
        guild_id: int,
        user_id: int,
        session_key: WarningSessionKey,
        parent_view: WarningWizardParent,
        draft_store: WarningDraftStore,
        *,
        session: WarningWizardSession | None,
    ) -> None:
        super().__init__(timeout=PANEL_TIMEOUT_SECONDS)
        self.guild_id = guild_id
        self.user_id = user_id
        self.session_key = session_key
        self.parent_view = parent_view
        self.draft_store = draft_store
        self.session = session or WarningWizardSession(draft_store, session_key)
        self.session.attach(self)

    async def cancel_callback(self, interaction: discord.Interaction) -> None:
        if await self.session.cancel(interaction, self):
            await interaction.response.edit_message(
                content=None, embed=self.parent_view.get_embed(), view=self.parent_view
            )

    async def on_timeout(self) -> None:
        self.session.finish(self)


class WarningScheduleView(WarningWizardView):
    """
    排程頻率選擇視圖（每天/每週/每月）。
    """

    def __init__(
        self,
        guild_id: int,
        user_id: int,
        session_key: WarningSessionKey,
        parent_view: WarningWizardParent,
        draft_store: WarningDraftStore,
        *,
        session: WarningWizardSession | None = None,
    ) -> None:
        super().__init__(guild_id, user_id, session_key, parent_view, draft_store, session=session)

        options = [
            discord.SelectOption(label=i18n.get_text("ui.freq_daily", guild_id), value="daily"),
            discord.SelectOption(label=i18n.get_text("ui.freq_weekly", guild_id), value="weekly"),
            discord.SelectOption(label=i18n.get_text("ui.freq_monthly", guild_id), value="monthly"),
        ]
        frequency_select = discord.ui.Select(placeholder=i18n.get_text("ui.freq_select", guild_id), options=options)
        frequency_select.callback = self.frequency_callback
        self.add_item(frequency_select)
        back_button = discord.ui.Button(
            label=i18n.get_text("ui.back", guild_id), style=discord.ButtonStyle.secondary
        )
        back_button.callback = self.back_callback
        self.add_item(back_button)
        cancel_button = discord.ui.Button(
            label=i18n.get_text("ui.cancel", guild_id), style=discord.ButtonStyle.secondary
        )
        cancel_button.callback = self.cancel_callback
        self.add_item(cancel_button)

    async def frequency_callback(self, interaction: discord.Interaction) -> None:
        if await self.session.draft_for(interaction, self) is None:
            return
        frequency_type = interaction.data["values"][0]
        await interaction.response.send_modal(
            WarningTimeModal(
                self.guild_id,
                frequency_type,
                self.user_id,
                self.session_key,
                self.parent_view,
                self.draft_store,
                session=self.session.handoff(self),
            )
        )

    async def back_callback(self, interaction: discord.Interaction) -> None:
        if await self.session.draft_for(interaction, self) is None:
            return
        await interaction.response.edit_message(
            content=i18n.get_text("ui.warning_target", self.guild_id),
            embed=None,
            view=WarningTargetView(
                self.guild_id, self.user_id, self.session_key, self.parent_view, self.draft_store,
                session=self.session.handoff(self),
            ),
        )

# ==============================================================================
#  精靈步驟 2：目標設定 (Targets)
# ==============================================================================
class WarningTargetView(WarningWizardView):
    """
    設定提醒發送頻道與標註身分組的視圖。
    """

    def __init__(
        self,
        guild_id: int,
        user_id: int,
        session_key: WarningSessionKey,
        parent_view: WarningWizardParent,
        draft_store: WarningDraftStore,
        *,
        session: WarningWizardSession | None = None,
    ) -> None:
        super().__init__(guild_id, user_id, session_key, parent_view, draft_store, session=session)

        # 頻道選擇
        channel_select = discord.ui.ChannelSelect(
            placeholder=i18n.get_text("ui.warning_channel", guild_id),
            channel_types=[discord.ChannelType.text],
            min_values=1, max_values=1
        )
        channel_select.callback = self.channel_callback
        self.add_item(channel_select)

        # 身分組選擇
        role_select = discord.ui.RoleSelect(
            placeholder=i18n.get_text("ui.warning_role", guild_id), min_values=0, max_values=1
        )
        role_select.callback = self.role_callback
        self.add_item(role_select)

        # 下一步按鈕
        next_button = discord.ui.Button(label=i18n.get_text("ui.next_step", guild_id),
                                        style=discord.ButtonStyle.primary)
        next_button.callback = self.next_callback
        self.add_item(next_button)
        back_button = discord.ui.Button(
            label=i18n.get_text("ui.back", guild_id), style=discord.ButtonStyle.secondary
        )
        back_button.callback = self.back_callback
        self.add_item(back_button)
        cancel_button = discord.ui.Button(
            label=i18n.get_text("ui.cancel", guild_id), style=discord.ButtonStyle.secondary
        )
        cancel_button.callback = self.cancel_callback
        self.add_item(cancel_button)

    async def channel_callback(self, interaction: discord.Interaction) -> None:
        wip_data = await self.session.draft_for(interaction, self)
        if wip_data is None:
            return
        wip_data["channel_id"] = interaction.data["values"][0]
        await interaction.response.defer()

    async def role_callback(self, interaction: discord.Interaction) -> None:
        wip_data = await self.session.draft_for(interaction, self)
        if wip_data is None:
            return
        if interaction.data["values"]:
            wip_data["role_id"] = interaction.data["values"][0]
        await interaction.response.defer()

    async def next_callback(self, interaction: discord.Interaction) -> None:
        wip_data = await self.session.draft_for(interaction, self)
        if wip_data is None:
            return
        if "channel_id" not in wip_data or not wip_data["channel_id"]:
            error_message = i18n.get_text("messages.error_channel_required", self.guild_id)
            await interaction.response.send_message(error_message, ephemeral=True)
            return

        view = WarningScheduleView(
            self.guild_id, self.user_id, self.session_key, self.parent_view, self.draft_store,
            session=self.session.handoff(self),
        )
        schedule_prompt = i18n.get_text("ui.warning_schedule", self.guild_id)
        await interaction.response.edit_message(content=schedule_prompt, view=view)

    async def back_callback(self, interaction: discord.Interaction) -> None:
        if await self.session.draft_for(interaction, self) is None:
            return
        await interaction.response.send_modal(
            WarningContentModal(
                self.guild_id,
                self.user_id,
                self.session_key,
                self.parent_view,
                self.draft_store,
                preserve_existing=True,
                session=self.session.handoff(self),
            )
        )

# ==============================================================================
#  精靈步驟 1：內容設定表單 (Content Modal)
# ==============================================================================
class WarningContentModal(discord.ui.Modal):
    """
    設定提醒內容（標題、內文、底部、縮圖與大圖）的表單。
    """

    def __init__(
        self,
        guild_id: int,
        user_id: int,
        session_key: WarningSessionKey,
        parent_view: WarningWizardParent,
        draft_store: WarningDraftStore,
        edit_id: str | None = None,
        preserve_existing: bool = False,
        *,
        session: WarningWizardSession | None = None,
    ) -> None:
        super().__init__(title=i18n.get_text("ui.modal_warning_content_title", guild_id)[:45])
        self.guild_id = guild_id
        self.user_id = user_id
        self.session_key = session_key
        self.parent_view = parent_view
        self.draft_store = draft_store
        self.session = session or WarningWizardSession(draft_store, session_key)
        self.session.attach(self)

        # 初始化暫存
        if not preserve_existing:
            self.session.start(edit_id)

        wip_content = self.session.defaults().get("content", {})

        self.title_input = discord.ui.TextInput(
            label=i18n.get_text("ui.input_warning_title", guild_id)[:45],
            default=wip_content.get("title", ""), required=False, max_length=256
        )
        self.add_item(self.title_input)

        self.desc_input = discord.ui.TextInput(
            label=i18n.get_text("ui.input_warning_desc", guild_id)[:45], style=discord.TextStyle.paragraph,
            default=wip_content.get("desc", ""), required=True, max_length=2000
        )
        self.add_item(self.desc_input)

        self.footer_input = discord.ui.TextInput(
            label=i18n.get_text("ui.input_warning_footer", guild_id)[:45],
            default=wip_content.get("footer", ""), required=False, max_length=1024
        )
        self.add_item(self.footer_input)

        self.thumbnail_input = discord.ui.TextInput(
            label=i18n.get_text("ui.input_warning_thumb", guild_id)[:45],
            default=wip_content.get("thumbnail", ""), required=False
        )
        self.add_item(self.thumbnail_input)

        self.image_input = discord.ui.TextInput(
            label=i18n.get_text("ui.input_warning_image", guild_id)[:45],
            default=wip_content.get("image", ""), required=False
        )
        self.add_item(self.image_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        wip_data = await self.session.draft_for(interaction, self)
        if wip_data is None:
            return
        wip_data["content"] = {
            "title": self.title_input.value.strip(),
            "desc": self.desc_input.value.strip(),
            "footer": self.footer_input.value.strip(),
            "thumbnail": self.thumbnail_input.value.strip(),
            "image": self.image_input.value.strip()
        }

        view = WarningTargetView(
            self.guild_id, self.user_id, self.session_key, self.parent_view, self.draft_store,
            session=self.session.handoff(self),
        )
        target_prompt = i18n.get_text("ui.warning_target", self.guild_id)
        await interaction.response.edit_message(content=target_prompt, embed=None, view=view)

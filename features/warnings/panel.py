import discord

from core.i18n import i18n
from core.ui_constants import MAX_SELECT_OPTIONS, PANEL_TIMEOUT_SECONDS, WARNING_PAGE_SIZE
from features.warnings.schedule import _parse_schedule_days as _parse_schedule_days
from features.warnings.schedule import _parse_schedule_time as _parse_schedule_time
from features.warnings.service import WarningStore
from features.warnings.wizard_state import WarningDraftStore, WarningPageState
from features.warnings.wizard_state import create_warning_session_key as _create_warning_session_key
from features.warnings.wizard_state import get_wip_warning as _get_wip_warning  # noqa: F401
from features.warnings.wizard_views import WarningContentModal
from features.warnings.wizard_views import WarningScheduleView as WarningScheduleView
from features.warnings.wizard_views import WarningTargetView as WarningTargetView
from features.warnings.wizard_views import WarningTimeModal as WarningTimeModal


def get_warnings(guild_id: int) -> dict:
    """
    取得指定伺服器的所有定時提醒排程。

    Args:
        guild_id: 伺服器 ID

    Returns:
        dict，鍵為提醒 ID，值為該筆提醒的設定資料
    """
    # 過濾出當前伺服器的設定
    return {key: value for key, value in WarningStore.data.items() if value.get("guild_id") == guild_id}


class WarningListSelect(discord.ui.Select):
    """用於列出單頁提醒供編輯、刪除或切換狀態。"""

    def __init__(
        self,
        guild_id: int,
        action: str,
        parent_view: "WarningSettingView",
        page: int,
        draft_store: WarningDraftStore,
    ) -> None:
        self.guild_id = guild_id
        self.action = action
        self.parent_view = parent_view
        self.draft_store = draft_store

        warning_items = list(get_warnings(guild_id).items())
        page_start = page * MAX_SELECT_OPTIONS
        page_items = warning_items[page_start:page_start + MAX_SELECT_OPTIONS]
        options = []
        for warning_id, warning_data in page_items:
            title = warning_data.get("content", {}).get("title", i18n.get_text("labels.untitled", guild_id))[:50]
            status_text = i18n.get_text(
                "labels.warning_active" if warning_data.get("active", True) else "labels.warning_paused", guild_id
            )
            identifier_text = i18n.get_text("labels.identifier", guild_id, identifier=warning_id)
            options.append(
                discord.SelectOption(
                    label=f"{title} ({status_text})"[:100],
                    value=warning_id,
                    description=identifier_text,
                )
            )

        super().__init__(placeholder=i18n.get_text("ui.select_warning", guild_id), options=options)

    async def callback(self, interaction: discord.Interaction) -> None:
        warning_id = self.values[0]
        if self.action == "edit":
            session_key = _create_warning_session_key(self.guild_id, interaction.user.id)
            await interaction.response.send_modal(
                WarningContentModal(
                    self.guild_id,
                    interaction.user.id,
                    session_key,
                    self.parent_view,
                    self.draft_store,
                    warning_id,
                )
            )

        elif self.action == "delete":
            await WarningStore.remove_warning(warning_id)
            updated_view = WarningSettingView(self.guild_id, self.draft_store, self.parent_view.page)
            await interaction.response.edit_message(content=None, embed=updated_view.get_embed(), view=updated_view)
            await interaction.followup.send(i18n.get_text("messages.warning_success_deleted", self.guild_id),
                                            ephemeral=True)

        elif self.action == "toggle":
            active = await WarningStore.toggle_warning(warning_id)
            if active is None:
                error_message = i18n.get_text("messages.error_warning_not_found", self.guild_id)
                await interaction.response.send_message(error_message, ephemeral=True)
                return
            status_text = i18n.get_text(
                "labels.warning_active" if active else "labels.warning_paused", self.guild_id
            )
            toggled_message = i18n.get_text("messages.warning_success_toggled", self.guild_id, status=status_text)

            updated_view = WarningSettingView(self.guild_id, self.draft_store, self.parent_view.page)
            await interaction.response.edit_message(content=None, embed=updated_view.get_embed(), view=updated_view)
            await interaction.followup.send(toggled_message, ephemeral=True)


class WarningSelectionView(discord.ui.View):
    """
    顯示提醒操作目標的分頁選單。
    """

    def __init__(
        self,
        guild_id: int,
        action: str,
        parent_view: "WarningSettingView",
        draft_store: WarningDraftStore,
        page: int = 0,
    ) -> None:
        super().__init__(timeout=PANEL_TIMEOUT_SECONDS)
        self.guild_id = guild_id
        self.action = action
        self.parent_view = parent_view
        self.draft_store = draft_store
        page_state = WarningPageState(len(get_warnings(guild_id)), MAX_SELECT_OPTIONS, page)
        self.total_pages = page_state.total_pages
        self.page = page_state.page
        self.add_item(WarningListSelect(guild_id, action, parent_view, self.page, draft_store))

        if page_state.has_previous:
            previous_button = discord.ui.Button(
                label=i18n.get_text("ui.previous_page", guild_id), style=discord.ButtonStyle.secondary
            )
            previous_button.callback = self.previous_page
            self.add_item(previous_button)
        if page_state.has_next:
            next_button = discord.ui.Button(
                label=i18n.get_text("ui.next_page", guild_id), style=discord.ButtonStyle.secondary
            )
            next_button.callback = self.next_page
            self.add_item(next_button)

        back_button = discord.ui.Button(
            label=i18n.get_text("ui.back", guild_id), style=discord.ButtonStyle.secondary
        )
        back_button.callback = self.back_to_main
        self.add_item(back_button)

    async def previous_page(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(
            view=WarningSelectionView(
                self.guild_id, self.action, self.parent_view, self.draft_store, self.page - 1
            )
        )

    async def next_page(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(
            view=WarningSelectionView(
                self.guild_id, self.action, self.parent_view, self.draft_store, self.page + 1
            )
        )

    async def back_to_main(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(
            content=None, embed=self.parent_view.get_embed(), view=self.parent_view
        )


class WarningActionSelect(discord.ui.Select):
    """主面板的一級菜單"""

    def __init__(
        self, guild_id: int, parent_view: "WarningSettingView", draft_store: WarningDraftStore
    ) -> None:
        self.guild_id = guild_id
        self.parent_view = parent_view
        self.draft_store = draft_store

        options = [
            discord.SelectOption(label=i18n.get_text("ui.add_warning", guild_id), value="add"),
            discord.SelectOption(label=i18n.get_text("ui.edit_warning", guild_id), value="edit"),
            discord.SelectOption(label=i18n.get_text("ui.toggle_warning", guild_id), value="toggle"),
            discord.SelectOption(label=i18n.get_text("ui.delete_warning", guild_id), value="delete"),
        ]
        super().__init__(placeholder=i18n.get_text("ui.warning_action", guild_id), options=options)

    async def callback(self, interaction: discord.Interaction) -> None:
        selected_value = self.values[0]

        if selected_value == "add":
            session_key = _create_warning_session_key(self.guild_id, interaction.user.id)
            await interaction.response.send_modal(
                WarningContentModal(
                    self.guild_id,
                    interaction.user.id,
                    session_key,
                    self.parent_view,
                    self.draft_store,
                )
            )
        else:
            # Edit, Toggle, Delete 必須要有現存資料才能操作
            warnings = get_warnings(self.guild_id)
            if not warnings:
                error_message = i18n.get_text("messages.error_no_warnings", self.guild_id)
                await interaction.response.send_message(error_message, ephemeral=True)
                return

            view = WarningSelectionView(self.guild_id, selected_value, self.parent_view, self.draft_store)
            target_prompt = i18n.get_text("messages.select_target_prompt", self.guild_id)
            await interaction.response.edit_message(content=target_prompt, embed=None, view=view)


# ==============================================================================
#  主面板視圖 (Main View)
# ==============================================================================
class WarningSettingView(discord.ui.View):
    """
    定時提醒設定的主面板視圖。
    """

    def __init__(self, guild_id: int, draft_store: WarningDraftStore, page: int = 0) -> None:
        super().__init__(timeout=PANEL_TIMEOUT_SECONDS)
        self.guild_id = guild_id
        self.draft_store = draft_store
        page_state = WarningPageState(len(get_warnings(guild_id)), WARNING_PAGE_SIZE, page)
        self.page_state = page_state
        self.total_pages = page_state.total_pages
        self.page = page_state.page
        self._build_items()

    def refreshed(self) -> "WarningSettingView":
        return WarningSettingView(self.guild_id, self.draft_store, self.page)

    def _build_items(self) -> None:
        self.clear_items()
        self.add_item(WarningActionSelect(self.guild_id, self, self.draft_store))
        if self.page_state.has_previous:
            previous_button = discord.ui.Button(
                label=i18n.get_text("ui.previous_page", self.guild_id),
                style=discord.ButtonStyle.secondary,
            )
            previous_button.callback = self.previous_page
            self.add_item(previous_button)
        if self.page_state.has_next:
            next_button = discord.ui.Button(
                label=i18n.get_text("ui.next_page", self.guild_id),
                style=discord.ButtonStyle.secondary,
            )
            next_button.callback = self.next_page
            self.add_item(next_button)

    async def previous_page(self, interaction: discord.Interaction) -> None:
        view = WarningSettingView(self.guild_id, self.draft_store, self.page - 1)
        await interaction.response.edit_message(embed=view.get_embed(), view=view)

    async def next_page(self, interaction: discord.Interaction) -> None:
        view = WarningSettingView(self.guild_id, self.draft_store, self.page + 1)
        await interaction.response.edit_message(embed=view.get_embed(), view=view)

    def get_embed(self) -> discord.Embed:
        """
        依目前設定產生定時提醒總覽的 Embed。

        Returns:
            顯示所有提醒排程摘要的 Embed
        """
        embed = discord.Embed(
            title=i18n.get_text("messages.warning_panel_title", self.guild_id),
            description=i18n.get_text("messages.warning_panel_desc", self.guild_id),
            color=discord.Color.purple()
        )

        warnings = get_warnings(self.guild_id)
        page_text = i18n.get_text(
            "labels.page_indicator", self.guild_id, current=self.page + 1, total=self.total_pages
        )
        list_header = i18n.get_text("messages.warning_list_header", self.guild_id, count=len(warnings))
        list_header = f"{list_header} - {page_text}"
        if not warnings:
            embed.add_field(name=list_header,
                            value=i18n.get_text("messages.warning_no_data", self.guild_id), inline=False)
        else:
            embed.add_field(name=list_header, value="​", inline=False)

            warning_items = list(warnings.items())
            page_start = self.page * WARNING_PAGE_SIZE
            for warning_id, warning_data in warning_items[page_start:page_start + WARNING_PAGE_SIZE]:
                title = warning_data.get("content", {}).get("title") or (
                    f"*({i18n.get_text('labels.untitled', self.guild_id)})*"
                )
                status_text = i18n.get_text(
                    "labels.warning_active" if warning_data.get("active", True) else "labels.warning_paused",
                    self.guild_id
                )

                channel_text = f"<#{warning_data['channel_id']}>" if warning_data.get("channel_id") else i18n.get_text(
                    "messages.value_not_set", self.guild_id)
                role_text = f"<@&{warning_data['role_id']}>" if warning_data.get("role_id") else i18n.get_text(
                    "labels.none_value", self.guild_id)

                schedule_config = warning_data.get("schedule", {})
                frequency_labels = {
                    "daily": i18n.get_text("labels.freq_daily", self.guild_id),
                    "weekly": i18n.get_text("labels.freq_weekly", self.guild_id),
                    "monthly": i18n.get_text("labels.freq_monthly", self.guild_id),
                }
                frequency_text = frequency_labels.get(
                    schedule_config.get("type"), i18n.get_text("labels.freq_unknown", self.guild_id)
                )
                schedule_text = f"{frequency_text} {schedule_config.get('time', '00:00')}"
                if schedule_config.get("days"):
                    schedule_text += f" ({','.join(map(str, schedule_config['days']))})"

                field_value = i18n.get_text(
                    "messages.warning_field_value",
                    self.guild_id,
                    channel=channel_text,
                    role=role_text,
                    schedule=schedule_text,
                )
                field_name = i18n.get_text(
                    "messages.warning_field_name", self.guild_id, title=title, status=status_text
                )
                embed.add_field(name=field_name, value=field_value, inline=False)

        return embed

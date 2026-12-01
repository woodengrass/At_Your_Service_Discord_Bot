import time
import uuid
from collections.abc import Callable
from typing import Protocol

import discord

from core.i18n import i18n
from core.ui_constants import PANEL_TIMEOUT_SECONDS
from features.warnings.service import WarningStore

WarningSessionKey = tuple[int, int, str]


def create_warning_session_key(guild_id: int, user_id: int) -> WarningSessionKey:
    return guild_id, user_id, uuid.uuid4().hex


class WarningDraftStore:
    """
    管理定時提醒設定精靈的暫存草稿與逾時生命週期。

    Args:
        clock: 取得單調時間的函式，供逾時判斷與測試使用
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._drafts: dict[WarningSessionKey, tuple[float, dict]] = {}

    def create(self, session_key: WarningSessionKey, initial_data: dict | None = None) -> dict:
        """
        建立一筆新的提醒設定草稿。

        Args:
            session_key: 設定流程的完整 session key
            initial_data: 編輯既有提醒時的初始資料

        Returns:
            可由目前精靈流程更新的草稿資料
        """
        draft = dict(initial_data or {})
        deadline = self._clock() + PANEL_TIMEOUT_SECONDS
        self._drafts[session_key] = deadline, draft
        return draft

    def get(self, session_key: WarningSessionKey) -> dict | None:
        """
        取得尚未逾時的提醒設定草稿。

        Args:
            session_key: 設定流程的完整 session key

        Returns:
            草稿資料；找不到或已逾時時回傳 None
        """
        draft_entry = self._drafts.get(session_key)
        if draft_entry is None:
            return None

        deadline, draft = draft_entry
        if self._clock() >= deadline:
            self.discard(session_key)
            return None
        return draft

    def discard(self, session_key: WarningSessionKey) -> None:
        """
        丟棄指定設定流程的草稿。

        Args:
            session_key: 設定流程的完整 session key
        """
        self._drafts.pop(session_key, None)

    def clear(self) -> None:
        """清除目前所有提醒設定草稿。"""
        self._drafts.clear()


class _WarningWizardStep(Protocol):
    def stop(self) -> None: ...


class WarningWizardSession:
    """Own the draft and the one wizard step currently allowed to use it."""

    def __init__(self, draft_store: WarningDraftStore, key: WarningSessionKey) -> None:
        self.key = key
        self._store = draft_store
        self._active_step: _WarningWizardStep | None = None

    def start(self, edit_id: str | None) -> None:
        initial_data = WarningStore.data.get(edit_id) if edit_id else None
        draft = self._store.create(self.key, initial_data)
        if edit_id:
            draft["id"] = edit_id

    def attach(self, step: _WarningWizardStep) -> None:
        self._active_step = step

    def defaults(self) -> dict:
        return self._store.get(self.key) or {}

    async def draft_for(self, interaction: discord.Interaction, step: _WarningWizardStep | None = None) -> dict | None:
        guild_id, user_id, _ = self.key
        if self._active_step is step and interaction.guild_id == guild_id and interaction.user.id == user_id:
            draft = self._store.get(self.key)
            if draft is not None:
                return draft
        error_message = i18n.get_text("messages.error_wip_not_found", guild_id)
        await interaction.response.send_message(error_message, ephemeral=True)
        return None

    def handoff(self, step: _WarningWizardStep) -> "WarningWizardSession":
        self._active_step = None
        step.stop()
        return self

    async def cancel(self, interaction: discord.Interaction, step: _WarningWizardStep) -> bool:
        if await self.draft_for(interaction, step) is None:
            return False
        self.finish(step)
        step.stop()
        return True

    def finish(self, step: _WarningWizardStep) -> None:
        """Release the draft when the current step saves, cancels, or times out."""
        if self._active_step is step:
            self._active_step = None
            self._store.discard(self.key)


async def get_wip_warning(
    interaction: discord.Interaction, session_key: WarningSessionKey, draft_store: WarningDraftStore
) -> dict | None:
    return await WarningWizardSession(draft_store, session_key).draft_for(interaction)


class WarningPageState:
    """計算定時提醒面板與選單的分頁範圍。"""

    def __init__(self, item_count: int, page_size: int, page: int) -> None:
        self.total_pages = max(1, (item_count + page_size - 1) // page_size)
        self.page = min(max(page, 0), self.total_pages - 1)

    @property
    def has_previous(self) -> bool:
        """判斷目前是否可切換至上一頁。"""
        return self.page > 0

    @property
    def has_next(self) -> bool:
        """判斷目前是否可切換至下一頁。"""
        return self.page < self.total_pages - 1

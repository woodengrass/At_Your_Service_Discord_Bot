import datetime
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.i18n import i18n
from core.ui_constants import PANEL_TIMEOUT_SECONDS
from features.warnings import cog, panel, repository
from features.warnings.wizard_state import WarningDraftStore, WarningPageState


@pytest.fixture
def draft_store() -> Iterator[WarningDraftStore]:
    """提供每個測試獨立的提醒草稿 store。"""
    store = WarningDraftStore()
    yield store
    store.clear()


def _make_interaction(guild_id: int, user_id: int) -> SimpleNamespace:
    """
    建立設定精靈 callback 測試所需的最小互動物件。

    Args:
        guild_id: 互動所在伺服器 ID
        user_id: 互動使用者 ID

    Returns:
        SimpleNamespace，模擬 Discord 互動
    """
    return SimpleNamespace(
        guild_id=guild_id,
        user=SimpleNamespace(id=user_id),
        response=SimpleNamespace(
            defer=AsyncMock(),
            edit_message=AsyncMock(),
            send_message=AsyncMock(),
            send_modal=AsyncMock(),
        ),
        followup=SimpleNamespace(send=AsyncMock()),
    )


def _make_parent_view() -> MagicMock:
    """建立設定精靈所需的主面板 mock。"""
    return MagicMock(page=0)


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["add", "edit"])
async def test_add_and_edit_open_independent_warning_drafts(
    bot_database: Path,
    monkeypatch: pytest.MonkeyPatch,
    draft_store: WarningDraftStore,
    action: str,
) -> None:
    monkeypatch.setattr(panel.WarningStore, "data", {})
    if action == "edit":
        await repository.set_warning("warning-1", {
            "guild_id": 100, "content": {"desc": "existing"},
            "schedule": {"type": "daily", "time": "12:00", "days": []},
        })
        await panel.WarningStore.load_cache()
    parent = panel.WarningSettingView(100, draft_store)
    menu = next(item for item in parent.children if isinstance(item, panel.WarningActionSelect))
    menu._values = [action]

    async def open_draft():
        interaction = _make_interaction(100, 200)
        await menu.callback(interaction)
        if action == "edit":
            selection_view = interaction.response.edit_message.await_args.kwargs["view"]
            selection = next(item for item in selection_view.children if isinstance(item, panel.WarningListSelect))
            assert {option.value for option in selection.options} == {"warning-1"}
            selection._values = ["warning-1"]
            interaction = _make_interaction(100, 200)
            await selection.callback(interaction)
        return interaction.response.send_modal.await_args.args[0]

    first = await open_draft()
    first_draft = draft_store.get(first.session_key)
    first_draft["channel_id"] = 301
    second = await open_draft()
    second_draft = draft_store.get(second.session_key)
    assert draft_store.get(first.session_key) is first_draft
    assert first_draft["channel_id"] == 301
    assert second_draft.get("channel_id") is None
    assert first_draft is not second_draft
    expected_desc = "existing" if action == "edit" else ""
    assert first.desc_input.default == second.desc_input.default == expected_desc
    assert first_draft.get("id") == second_draft.get("id") == ("warning-1" if action == "edit" else None)


@pytest.mark.asyncio
async def test_back_and_frequency_handoffs_keep_the_same_draft(draft_store: WarningDraftStore) -> None:
    session_key = panel._create_warning_session_key(100, 200)
    draft = draft_store.create(session_key, {"channel_id": 301, "schedule": {"time": "13:47", "days": [5]}})
    schedule = panel.WarningScheduleView(100, 200, session_key, _make_parent_view(), draft_store)
    back = _make_interaction(100, 200)
    await schedule.back_callback(back)
    target = back.response.edit_message.await_args.kwargs["view"]
    assert schedule.is_finished()
    assert await target.session.draft_for(back, target) is draft

    forward = _make_interaction(100, 200)
    await target.next_callback(forward)
    reopened_schedule = forward.response.edit_message.await_args.kwargs["view"]
    frequency = _make_interaction(100, 200)
    frequency.data = {"values": ["weekly"]}
    await reopened_schedule.frequency_callback(frequency)
    time_modal = frequency.response.send_modal.await_args.args[0]
    assert target.is_finished()
    assert reopened_schedule.is_finished()
    assert time_modal.frequency_type == "weekly"
    assert time_modal.time_input.default == "13:47"
    assert time_modal.days_input.default == "5"
    assert await time_modal.session.draft_for(frequency, time_modal) is draft


@pytest.mark.asyncio
async def test_view_timeout_removes_only_its_session(draft_store: WarningDraftStore) -> None:
    """目前精靈 view 逾時時只應清除自己的草稿。"""
    expired_key = panel._create_warning_session_key(100, 200)
    remaining_key = panel._create_warning_session_key(100, 200)
    draft_store.create(expired_key)
    draft_store.create(remaining_key)
    view = panel.WarningTargetView(100, 200, expired_key, _make_parent_view(), draft_store)

    await view.on_timeout()

    assert draft_store.get(expired_key) is None
    assert draft_store.get(remaining_key) is not None


@pytest.mark.asyncio
async def test_cancel_removes_only_its_session(draft_store: WarningDraftStore) -> None:
    """取消流程只應刪除目前 view 持有的完整 session key。"""
    cancelled_key = panel._create_warning_session_key(100, 200)
    remaining_key = panel._create_warning_session_key(100, 200)
    draft_store.create(cancelled_key)
    draft_store.create(remaining_key)
    parent_view = _make_parent_view()
    view = panel.WarningTargetView(100, 200, cancelled_key, parent_view, draft_store)
    interaction = _make_interaction(100, 200)

    await view.cancel_callback(interaction)

    assert draft_store.get(cancelled_key) is None
    assert draft_store.get(remaining_key) is not None
    assert view.is_finished()
    interaction.response.edit_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_success_removes_only_its_session(
    monkeypatch: pytest.MonkeyPatch,
    draft_store: WarningDraftStore,
) -> None:
    """儲存成功只應刪除目前 modal 持有的完整 session key。"""
    saved_key = panel._create_warning_session_key(100, 200)
    remaining_key = panel._create_warning_session_key(100, 200)
    draft_store.create(saved_key, {"channel_id": 300, "content": {"desc": "content"}})
    draft_store.create(remaining_key)
    set_warning = AsyncMock()
    monkeypatch.setattr(panel.WarningStore, "set_warning", set_warning)
    parent_view = _make_parent_view()
    modal = panel.WarningTimeModal(100, "daily", 200, saved_key, parent_view, draft_store)
    modal.time_input._value = "12:30"
    interaction = _make_interaction(100, 200)

    await modal.on_submit(interaction)

    assert draft_store.get(saved_key) is None
    assert draft_store.get(remaining_key) is not None
    set_warning.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", ["missing", "wrong-owner", "expired"])
async def test_invalid_warning_interactions_reply_without_changing_another_draft(invalid: str) -> None:
    current_time = [0.0]
    draft_store = WarningDraftStore(clock=lambda: current_time[0])
    session_key = panel._create_warning_session_key(100, 200)
    if invalid != "missing":
        draft_store.create(session_key, {"channel_id": 301})
    if invalid == "expired":
        current_time[0] = PANEL_TIMEOUT_SECONDS
    other_key = panel._create_warning_session_key(100, 200)
    draft_store.create(other_key, {"channel_id": 302})
    view = panel.WarningTargetView(100, 200, session_key, _make_parent_view(), draft_store)
    interaction = _make_interaction(100, 201 if invalid == "wrong-owner" else 200)

    await view.cancel_callback(interaction)

    interaction.response.send_message.assert_awaited_once_with(
        i18n.get_text("messages.error_wip_not_found", 100), ephemeral=True,
    )
    interaction.response.edit_message.assert_not_awaited()
    assert draft_store.get(other_key) == {"channel_id": 302}
    assert draft_store.get(session_key) == ({"channel_id": 301} if invalid == "wrong-owner" else None)


def test_cog_unload_clears_draft_store(draft_store: WarningDraftStore) -> None:
    """Cog 卸載時應停止排程並清除未完成草稿。"""
    session_key = panel._create_warning_session_key(100, 200)
    draft_store.create(session_key)
    warning_task = SimpleNamespace(check_warning_task=MagicMock(), draft_store=draft_store)

    cog.WarningTask.cog_unload(warning_task)

    warning_task.check_warning_task.cancel.assert_called_once()
    assert draft_store.get(session_key) is None


@pytest.mark.asyncio
async def test_warning_loop_delivers_due_reminders_and_preserves_drafts(
    bot_database: Path,
    monkeypatch: pytest.MonkeyPatch,
    draft_store: WarningDraftStore,
) -> None:
    class FixedClock(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            instant = cls(2026, 1, 5, 4, 0, tzinfo=datetime.timezone.utc)
            return instant.astimezone(tz)

    monkeypatch.setattr(cog, "datetime", SimpleNamespace(datetime=FixedClock))
    session_key = panel._create_warning_session_key(100, 200)
    draft = draft_store.create(session_key, {"channel_id": 999, "content": {"desc": "draft"}})
    monkeypatch.setattr(cog.WarningStore, "data", {})
    for name, active, time, days in [
        ("due", True, "12:00", [1]), ("paused", False, "12:00", [1]),
        ("later", True, "12:01", [1]), ("wrong-day", True, "12:00", [2]),
    ]:
        await repository.set_warning(name, {
            "guild_id": 100, "channel_id": 300, "role_id": 401, "active": active,
            "schedule": {"type": "weekly", "time": time, "days": days},
            "content": {"title": name, "desc": "Reminder for [people] in [server]"},
        })
    await cog.WarningStore.load_cache()
    channel = SimpleNamespace(send=AsyncMock())
    guild = SimpleNamespace(name="Test guild", members=[object(), object()], get_channel={300: channel}.get)
    warning_task = object.__new__(cog.WarningTask)
    warning_task.bot = SimpleNamespace(get_guild={100: guild}.get)
    warning_task.draft_store = draft_store
    await warning_task.check_warning_task()

    channel.send.assert_awaited_once()
    sent = channel.send.await_args.kwargs
    assert sent["content"] == "<@&401>"
    assert sent["embed"].title == "due"
    assert sent["embed"].description == "Reminder for 2 in Test guild"
    assert draft_store.get(session_key) is draft
    assert draft == {"channel_id": 999, "content": {"desc": "draft"}}


@pytest.mark.parametrize(
    ("item_count", "page_size", "page", "expected_page", "total_pages"),
    [(0, 10, 0, 0, 1), (11, 10, -1, 0, 2), (11, 10, 9, 1, 2)],
)
def test_warning_page_state_clamps_page(
    item_count: int,
    page_size: int,
    page: int,
    expected_page: int,
    total_pages: int,
) -> None:
    """分頁狀態應在資料數量變動後維持合法範圍。"""
    page_state = WarningPageState(item_count, page_size, page)

    assert page_state.page == expected_page
    assert page_state.total_pages == total_pages


@pytest.mark.asyncio
async def test_toggle_missing_warning_acknowledges_interaction(
    monkeypatch: pytest.MonkeyPatch,
    draft_store: WarningDraftStore,
) -> None:
    """選取後提醒遭刪除時，toggle callback 仍應回覆操作失敗。"""
    monkeypatch.setattr(panel.WarningStore, "data", {"warning-1": {"guild_id": 100}})
    toggle_warning = AsyncMock(return_value=None)
    monkeypatch.setattr(panel.WarningStore, "toggle_warning", toggle_warning)
    parent_view = MagicMock(page=0)
    warning_select = panel.WarningListSelect(100, "toggle", parent_view, 0, draft_store)
    warning_select._values = ["warning-1"]
    interaction = _make_interaction(100, 200)

    await warning_select.callback(interaction)

    toggle_warning.assert_awaited_once_with("warning-1")
    interaction.response.send_message.assert_awaited_once()
    interaction.response.edit_message.assert_not_awaited()
    interaction.followup.send.assert_not_awaited()


@pytest.mark.parametrize("value", ["00:00", " 23:59 "])
def test_parse_schedule_time_accepts_valid_24_hour_time(value: str) -> None:
    """合法的 24 小時制時間應通過驗證。"""
    assert panel._parse_schedule_time(value) == value.strip()


@pytest.mark.parametrize(
    "value",
    ["9:05", "24:00", "23:60", "12:30 extra"],
)
def test_parse_schedule_time_rejects_invalid_time(value: str) -> None:
    """格式不完整或超出範圍的時間應被拒絕。"""
    assert panel._parse_schedule_time(value) is None


@pytest.mark.parametrize(
    ("value", "frequency_type", "expected"),
    [("1,2,7", "weekly", [1, 2, 7]), (" 1, 15,31 ", "monthly", [1, 15, 31])],
)
def test_parse_schedule_days_accepts_valid_days(
    value: str,
    frequency_type: str,
    expected: list[int],
) -> None:
    """合法的週與月日期列表應完整轉成整數。"""
    assert panel._parse_schedule_days(value, frequency_type) == expected


@pytest.mark.parametrize(
    ("value", "frequency_type"),
    [
        ("", "weekly"),
        ("1,,2", "weekly"),
        ("1.5,2", "weekly"),
        ("0,1", "weekly"),
        ("1,8", "weekly"),
        ("31,32", "monthly"),
        ("1", "daily"),
    ],
)
def test_parse_schedule_days_rejects_malformed_or_out_of_range_days(
    value: str,
    frequency_type: str,
) -> None:
    """空值、畸形 token 與超出頻率範圍的日期皆應被拒絕。"""
    assert panel._parse_schedule_days(value, frequency_type) is None

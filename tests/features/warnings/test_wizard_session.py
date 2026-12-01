from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from core.ui_constants import PANEL_TIMEOUT_SECONDS
from features.warnings.wizard_state import WarningDraftStore, WarningWizardSession, create_warning_session_key


def test_drafts_are_isolated_by_owner_and_session() -> None:
    draft_store = WarningDraftStore()
    first_key = create_warning_session_key(100, 200)
    keys = [
        first_key,
        create_warning_session_key(100, 200),
        (101, 200, first_key[2]),
        (100, 201, first_key[2]),
    ]
    for channel_id, key in enumerate(keys, 300):
        draft_store.create(key, {"channel_id": channel_id})
    assert [draft_store.get(key)["channel_id"] for key in keys] == [300, 301, 302, 303]


def test_draft_is_evicted_at_its_deadline() -> None:
    current_time = [0.0]
    draft_store = WarningDraftStore(clock=lambda: current_time[0])
    session_key = create_warning_session_key(100, 200)
    draft = draft_store.create(session_key)
    current_time[0] = PANEL_TIMEOUT_SECONDS - 0.001
    assert draft_store.get(session_key) is draft
    current_time[0] = PANEL_TIMEOUT_SECONDS
    assert draft_store.get(session_key) is None
    assert session_key not in draft_store._drafts


@pytest.mark.asyncio
async def test_only_the_current_warning_step_can_use_or_finish_its_draft() -> None:
    draft_store = WarningDraftStore()
    key = create_warning_session_key(100, 200)
    draft = draft_store.create(key, {"channel_id": 12})
    session = WarningWizardSession(draft_store, key)
    first_step, second_step = discord.ui.View(), discord.ui.View()
    owner = SimpleNamespace(
        guild_id=100, user=SimpleNamespace(id=200), response=SimpleNamespace(send_message=AsyncMock())
    )
    other_guild = SimpleNamespace(
        guild_id=101, user=owner.user, response=SimpleNamespace(send_message=AsyncMock())
    )
    other_user = SimpleNamespace(
        guild_id=100, user=SimpleNamespace(id=201), response=SimpleNamespace(send_message=AsyncMock())
    )
    session.attach(first_step)

    session.handoff(first_step).attach(second_step)
    assert first_step.is_finished()
    session.finish(first_step)
    assert draft_store.get(key) is draft
    assert await session.draft_for(owner, first_step) is None
    assert await session.draft_for(owner, second_step) is draft
    assert not await session.cancel(other_guild, second_step)
    assert not await session.cancel(other_user, second_step)
    assert draft_store.get(key) == {"channel_id": 12}

    assert await session.cancel(owner, second_step)
    assert second_step.is_finished()
    assert draft_store.get(key) is None

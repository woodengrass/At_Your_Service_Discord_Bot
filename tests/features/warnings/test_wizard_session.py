from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from features.warnings.wizard_state import WarningDraftStore, WarningWizardSession, create_warning_session_key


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

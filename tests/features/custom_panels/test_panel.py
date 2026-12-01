from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import aiosqlite
import pytest

from features.custom_panels.panel import CustomPanelEditorView, PanelPublishSelect
from features.custom_panels.repository import get_all_data


@pytest.mark.parametrize("failure", ["save", "attach_view"])
async def test_failed_publish_leaves_no_message_or_saved_panel(bot_database: Path, failure: str) -> None:
    if failure == "save":
        async with aiosqlite.connect(bot_database) as conn:
            await conn.execute(
                """
                CREATE TRIGGER reject_panel BEFORE INSERT ON custom_panels
                BEGIN
                    SELECT RAISE(ABORT, 'panel storage failed');
                END
                """
            )

    view_error = RuntimeError("view registration failed") if failure == "attach_view" else None
    message = SimpleNamespace(id=943, delete=AsyncMock(), edit=AsyncMock(side_effect=view_error))
    channel = SimpleNamespace(id=942, mention="<#942>", send=AsyncMock(return_value=message))
    interaction = SimpleNamespace(
        guild=SimpleNamespace(id=941, get_channel=Mock(return_value=channel)),
        client=SimpleNamespace(add_view=Mock(side_effect=view_error)),
        response=SimpleNamespace(defer=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
        message=SimpleNamespace(edit=AsyncMock()),
    )
    select = PanelPublishSelect(CustomPanelEditorView(interaction))
    select._values = [channel]

    await select.callback(interaction)

    message.delete.assert_awaited_once()
    assert await get_all_data() == {"panels": {}}
    interaction.followup.send.assert_awaited_once_with("處理時發生錯誤，請稍後再試。", ephemeral=True)

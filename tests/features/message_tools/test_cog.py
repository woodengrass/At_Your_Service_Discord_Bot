import datetime
from collections.abc import AsyncIterator
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from features.message_tools import cog as message_tools_cog
from features.message_tools.cog import MessageTools


class FakeHistoryMessage:
    """提供聊天匯出測試所需的最小訊息介面。"""

    def __init__(self, content: str, index: int) -> None:
        self.content = content
        self.created_at = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)
        self.author = SimpleNamespace(display_name=f"user-{index}")


class FakeExportChannel:
    """模擬可讀取歷史並接收純文字分片的 Discord 頻道。"""

    def __init__(self, messages: list[FakeHistoryMessage]) -> None:
        self.name = "general"
        self.mention = "<#100>"
        self.messages = messages
        self.uploaded_contents: list[bytes] = []
        self.history_exhausted = False
        self.uploaded_after_exhaustion: list[bool] = []

    async def history(self, **options: object) -> AsyncIterator[FakeHistoryMessage]:
        """依序產生測試訊息。"""
        messages = self.messages if options.get("oldest_first") else reversed(self.messages)
        for message in messages:
            yield message
        self.history_exhausted = True

    async def send(self, content: str, file: discord.File) -> None:
        """在檔案被刪除前讀取並保存上傳的文字內容。"""
        file.fp.seek(0)
        self.uploaded_contents.append(file.fp.read())
        self.uploaded_after_exhaustion.append(self.history_exhausted)


@pytest.mark.asyncio
async def test_chat_export_uploads_all_rows_in_order_before_history_is_exhausted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """大量匯出應逐片上傳，不需先把所有訊息保存在記憶體。"""
    messages = [FakeHistoryMessage(letter * 40, index) for index, letter in enumerate("abc")]
    channel = FakeExportChannel(messages)
    interaction = SimpleNamespace(
        guild=SimpleNamespace(id=100),
        channel=channel,
        response=SimpleNamespace(defer=AsyncMock()),
        edit_original_response=AsyncMock(),
    )
    monkeypatch.setattr(message_tools_cog, "EXPORT_CHUNK_MAX_BYTES", 80)
    cog = MessageTools()

    await MessageTools.export_chat.callback(cog, interaction, hours=0, limit=0)

    assert len(channel.uploaded_contents) == 3
    assert all(0 < len(chunk) <= 80 for chunk in channel.uploaded_contents)
    timestamp = messages[0].created_at.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    assert b"".join(channel.uploaded_contents).decode("utf-8").splitlines() == [
        f"[{timestamp}] user-0: {'a' * 40}",
        f"[{timestamp}] user-1: {'b' * 40}",
        f"[{timestamp}] user-2: {'c' * 40}",
    ]
    assert channel.uploaded_after_exhaustion[0] is False
    assert channel.history_exhausted

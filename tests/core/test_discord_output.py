from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from core.discord_output import send_ai_text_result, split_text_once


def test_split_text_prefers_a_paragraph_break_when_both_parts_fit() -> None:
    first_paragraph = "a" * 3000
    rest = "\n\n" + "b" * 500 + "\n" + "c" * 1500
    assert split_text_once(first_paragraph + rest) == (first_paragraph, rest)

    text = first_paragraph + "\n\n" + "b" * 5190
    first, second = split_text_once(text)
    assert first + second == text
    assert max(len(first), len(second)) <= 4096


@pytest.mark.asyncio
@pytest.mark.parametrize(("length", "delivery"), [(4096, None), (8192, "embed"), (8193, "file")])
async def test_ai_reply_delivers_the_entire_result_within_discord_limits(
    length: int, delivery: str | None,
) -> None:
    text = ("第一段內容\n\n第二段內容🙂" * length)[:length]
    channel = SimpleNamespace(send=AsyncMock())
    message = SimpleNamespace(edit=AsyncMock(), channel=channel)

    await send_ai_text_result(message, "title", text, "footer", "result.txt", discord.Color.blue())

    message.edit.assert_awaited_once()
    first = message.edit.await_args.kwargs["embed"].description
    assert 0 < len(first) <= 4096
    if delivery is None:
        channel.send.assert_not_awaited()
        assert first == text
    else:
        channel.send.assert_awaited_once()
        sent = channel.send.await_args.kwargs
        assert sent.keys() == {delivery}
        if delivery == "embed":
            second = sent["embed"].description
            assert 0 < len(second) <= 4096
        else:
            attachment = sent["file"]
            assert attachment.filename == "result.txt"
            second = attachment.fp.read().decode("utf-8")
        assert first + second == text

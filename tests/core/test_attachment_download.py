import tempfile
from collections.abc import AsyncIterator
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.attachment_download import AttachmentTooLargeError, attachment_file, download_attachment


@pytest.mark.asyncio
async def test_attachment_download_enforces_limits_and_removes_temporary_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    attachment = SimpleNamespace(filename="attachment.png", size=6, url="https://cdn.example/attachment.png")
    session = MagicMock()
    response = session.get.return_value.__aenter__.return_value
    response.status = 200
    response.content_length = None
    download = partial(download_attachment, session, max_bytes=5)
    reject_body = MagicMock(side_effect=AssertionError("must not read an oversized body"))
    response.content.iter_chunked = reject_body

    with pytest.raises(AttachmentTooLargeError):
        async with attachment_file(attachment, download):
            pytest.fail("declared oversized attachment was accepted")
    session.get.assert_not_called()
    assert list(tmp_path.iterdir()) == []

    attachment.size = 5
    response.content_length = 6
    with pytest.raises(AttachmentTooLargeError):
        async with attachment_file(attachment, download):
            pytest.fail("oversized HTTP response was accepted")
    assert list(tmp_path.iterdir()) == []

    async def exact_limit(_: int) -> AsyncIterator[bytes]:
        yield b"abc"
        yield b"de"

    response.content_length = None
    response.content.iter_chunked = exact_limit
    async with attachment_file(attachment, download) as filename:
        assert Path(filename).read_bytes() == b"abcde"
    assert not Path(filename).exists()

    class InspectDownload:
        async def __aenter__(self) -> SimpleNamespace:
            return SimpleNamespace(status=200, content_length=None, content=self)

        async def __aexit__(self, *_: object) -> None:
            (partial_file,) = tmp_path.iterdir()
            assert partial_file.read_bytes() == b"abcde"

        async def iter_chunked(self, _: int) -> AsyncIterator[bytes]:
            yield b"abcde"
            yield b"f"
            pytest.fail("continued reading after exceeding the limit")

    session.get = MagicMock(return_value=InspectDownload())
    with pytest.raises(AttachmentTooLargeError):
        async with attachment_file(attachment, download):
            pytest.fail("oversized stream was accepted")
    assert list(tmp_path.iterdir()) == []

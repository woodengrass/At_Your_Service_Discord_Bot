import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

import aiohttp
import discord

logger = logging.getLogger(__name__)
CHUNK_SIZE_BYTES = 64 * 1024


class AttachmentTooLargeError(ValueError):
    """The attachment exceeds the configured byte limit."""


def attachment_exceeds_limit(attachment: discord.Attachment, max_bytes: int) -> bool:
    """Check Discord's declared size before starting download or announcing progress."""
    return attachment.size > max_bytes


async def download_attachment(
    session: aiohttp.ClientSession | None,
    attachment: discord.Attachment,
    temp_filename: str,
    *,
    max_bytes: int,
    too_large: type[AttachmentTooLargeError] = AttachmentTooLargeError,
    failure_message: str = "Attachment download failed: {status}",
) -> None:
    """Stream an attachment into a file managed by attachment_file."""
    if attachment_exceeds_limit(attachment, max_bytes):
        raise too_large
    if session is None:
        raise RuntimeError("HTTP session 尚未初始化")

    async with session.get(attachment.url) as response:
        if response.status != 200:
            raise RuntimeError(failure_message.format(status=response.status))
        content_length = getattr(response, "content_length", None)
        if content_length is not None and content_length > max_bytes:
            raise too_large
        downloaded_bytes = 0
        with open(temp_filename, "wb") as temp_file:
            async for chunk in response.content.iter_chunked(CHUNK_SIZE_BYTES):
                downloaded_bytes += len(chunk)
                if downloaded_bytes > max_bytes:
                    raise too_large
                temp_file.write(chunk)


@asynccontextmanager
async def attachment_file(
    attachment: discord.Attachment,
    download: Callable[[discord.Attachment, str], Awaitable[None]],
) -> AsyncIterator[str]:
    """Keep the downloaded attachment available only while the caller processes it."""
    with NamedTemporaryFile(delete=False, suffix=Path(attachment.filename).suffix) as temp_file:
        temp_filename = temp_file.name
    try:
        await download(attachment, temp_filename)
        yield temp_filename
    finally:
        try:
            Path(temp_filename).unlink(missing_ok=True)
        except OSError:
            logger.exception("Could not remove attachment temporary file %s", temp_filename)

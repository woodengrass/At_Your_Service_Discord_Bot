import io
import re
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Self

import imagehash
import pytest
from PIL import Image

from core.guild_setting_definitions import LINK_CHECKER_ENABLED, LINK_CHECKER_IMAGE_HASH, LINK_CHECKER_QR_CODE
from core.guild_settings import GuildSettings
from features.link_checker import image_safety
from features.link_checker.cog import ImageFileTooLargeError, LinkChecker


class FakeContent:
    """模擬 aiohttp 串流回應內容。"""

    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = chunks

    async def iter_chunked(self, chunk_size: int) -> AsyncIterator[bytes]:
        """依序產生預先指定的資料區塊。"""
        for chunk in self.chunks:
            yield chunk


class FakeResponse:
    """模擬可作為 async context manager 的 HTTP 回應。"""

    def __init__(self, chunks: list[bytes], status: int = 200) -> None:
        self.status = status
        self.content = FakeContent(chunks)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: object | None,
    ) -> None:
        return None


@pytest.mark.asyncio
async def test_image_downloader_reports_its_feature_specific_size_error(tmp_path: Path) -> None:
    checker = object.__new__(LinkChecker)
    checker.max_image_bytes = 5
    checker.session = None
    attachment = SimpleNamespace(size=6, url="https://cdn.example/image.png")

    with pytest.raises(ImageFileTooLargeError):
        await checker._download_image_attachment(attachment, str(tmp_path / "image.png"))


def test_image_limits_reject_an_otherwise_matching_image(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    image_filename = tmp_path / "matching.png"
    image = Image.new("RGB", (10, 10), "red")
    image.putpixel((4, 4), (0, 0, 255))
    image.save(image_filename)
    hashes = ((str(imagehash.phash(image)), "matching image"),)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 200)

    assert image_safety.process_image(str(image_filename), False, hashes, max_pixels=100) == ([], "matching image")
    assert image_safety.process_image(str(image_filename), False, hashes, max_pixels=99) == ([], None)

    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 99)
    assert image_safety.process_image(str(image_filename), False, hashes, max_pixels=100) == ([], None)


@pytest.mark.asyncio
async def test_message_processes_images_sequentially_and_deletes_temp_files(
    settings_database: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """每個圖片應在處理與刪除暫存檔後，才開始下載下一個附件。"""
    checker = object.__new__(LinkChecker)
    checker.url_pattern = re.compile(r"https?://[^\s]+")
    checker.max_image_bytes = 1024
    checker.max_image_pixels = 100
    await GuildSettings.set(100, LINK_CHECKER_ENABLED, True)
    await GuildSettings.set(100, LINK_CHECKER_QR_CODE, True)
    await GuildSettings.set(100, LINK_CHECKER_IMAGE_HASH, False)
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(downloads))
    events: list[str] = []
    active_files_at_download: list[list[Path]] = []
    colors = {"first.png": (255, 0, 0), "last.png": (0, 0, 255)}

    def get(url: str) -> FakeResponse:
        filename = url.rsplit("/", 1)[-1]
        events.append(f"download:{filename}")
        active_files_at_download.append(sorted(downloads.iterdir()))
        if filename == "broken.png":
            return FakeResponse([], status=503)
        data = io.BytesIO()
        Image.new("RGB", (4, 4), colors[filename]).save(data, format="PNG")
        return FakeResponse([data.getvalue()])

    def decode(image: Image.Image) -> list:
        events.append(f"process:{image.getpixel((0, 0))}")
        return []

    checker.session = SimpleNamespace(get=get)
    monkeypatch.setattr(image_safety, "decode_qr_codes", decode)
    message = SimpleNamespace(
        author=SimpleNamespace(id=200, bot=False),
        guild=SimpleNamespace(id=100),
        content="",
        attachments=[
            SimpleNamespace(filename=name, content_type="image/png", size=128, url=f"https://cdn.example/{name}")
            for name in ("first.png", "broken.png", "last.png")
        ],
    )

    await checker.on_message(message)

    assert events == [
        "download:first.png", "process:(255, 0, 0)",
        "download:broken.png", "download:last.png", "process:(0, 0, 255)",
    ]
    assert [len(files) for files in active_files_at_download] == [1, 1, 1]
    assert len({files[0] for files in active_files_at_download}) == 3
    assert list(downloads.iterdir()) == []

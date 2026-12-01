from pathlib import Path
from types import SimpleNamespace

import pytest

from features.voice_transcribe.cog import AudioFileTooLargeError, VoiceTranscribe


@pytest.mark.asyncio
async def test_voice_downloader_reports_its_feature_specific_size_error(tmp_path: Path) -> None:
    cog = object.__new__(VoiceTranscribe)
    cog.max_audio_bytes = 5
    cog.session = None
    attachment = SimpleNamespace(size=6, url="https://cdn.example/audio.mp3")

    with pytest.raises(AudioFileTooLargeError):
        await cog._download_attachment(attachment, str(tmp_path / "audio.mp3"))

import os
import subprocess
import sys
from pathlib import Path


def test_setup_without_optional_api_keys_loads_unrelated_features(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    environment = {**os.environ, "PYTHONPATH": str(root), "BOT_DB_PATH": str(tmp_path / "bot.db")}
    for key in ("GROQ_API_KEY", "GOOGLE_SAFE_BROWSING_KEY"):
        environment.pop(key, None)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import asyncio
from unittest.mock import AsyncMock, Mock, patch

from bot import bot

async def check_startup():
    async with bot:
        with patch.object(bot.tree, "sync", AsyncMock(return_value=[])) as sync:
            await bot.setup_hook()
            sync.assert_awaited_once()
        assert {"HoneypotMonitor", "TicketSystem", "WarningTask", "WelcomeListener"} <= bot.cogs.keys()
        assert {"welcome_setting", "warning_setting"} <= {command.name for command in bot.tree.get_commands()}
        assert bot.cogs["ChatSummary"].client is None
        assert bot.cogs["VoiceTranscribe"].client is None
        link_checker = bot.cogs["LinkChecker"]
        with patch.object(link_checker.session, "get", Mock()) as get:
            assert await link_checker.check_google_safe_browsing("https://example.com")
            get.assert_not_called()

asyncio.run(check_startup())
""",
        ],
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr

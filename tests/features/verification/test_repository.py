from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from core.database import close_db, init_db
from features.verification import repository


@pytest.fixture
async def database(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> AsyncIterator[None]:
    monkeypatch.setenv("BOT_DB_PATH", str(tmp_path / "bot.db"))
    await init_db()
    try:
        yield
    finally:
        await close_db()


@pytest.mark.asyncio
async def test_review_creation_state_transitions_are_conditional(
    database: None,
) -> None:
    """同一筆 pending 紀錄只能被取得一次，完成後必須帶有對應頻道。"""
    await repository.set_pending(100, 200, 3)

    assert await repository.claim_review_creation(100, 200) is True
    assert await repository.claim_review_creation(100, 200) is False
    assert await repository.set_review_channel(100, 200, 300) is True
    assert await repository.complete_review_creation(100, 200, 301) is False
    assert await repository.complete_review_creation(100, 200, 300) is True

    entry = await repository.get_entry(100, 200)
    assert entry == {"risk_score": 3, "status": "flagged", "review_channel_id": 300}


@pytest.mark.asyncio
async def test_reset_review_creation_returns_entry_to_pending(
    database: None,
) -> None:
    """建立流程失敗後應清空頻道 ID，讓使用者可以重新發起審核。"""
    await repository.set_pending(100, 200, 3)
    await repository.claim_review_creation(100, 200)
    await repository.set_review_channel(100, 200, 300)

    assert await repository.reset_review_creation(100, 200) is True
    assert await repository.reset_review_creation(100, 200) is False

    entry = await repository.get_entry(100, 200)
    assert entry == {"risk_score": 3, "status": "pending", "review_channel_id": None}


@pytest.mark.asyncio
async def test_create_pending_does_not_overwrite_review_creation(database: None) -> None:
    """補救流程的並行點擊不得把已取得的審核建立權重設為 pending。"""
    await repository.set_pending(100, 200, 3)
    assert await repository.claim_review_creation(100, 200) is True

    assert await repository.create_pending(100, 200, 1) is False

    entry = await repository.get_entry(100, 200)
    assert entry == {"risk_score": 3, "status": "review_creating", "review_channel_id": None}

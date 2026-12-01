import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import aiosqlite
import discord
import pytest

from core.guild_setting_definitions import (
    VERIFICATION_ENABLED,
    VERIFICATION_NEW_ACCOUNT_DAYS,
    VERIFICATION_RESTRICTED_ROLE_ID,
    VERIFICATION_REVIEW_ROLE_ID,
    VERIFICATION_RISK_THRESHOLD,
    VERIFICATION_VERIFIED_ROLE_ID,
)
from core.guild_settings import GuildSettings
from core.i18n import i18n
from features.verification import cog as verification_cog
from features.verification import interactions, repository


class FakeReviewMember:
    """提供審核頻道建立測試所需且可作為權限覆寫鍵值的成員介面。"""

    def __init__(self) -> None:
        self.id = 200
        self.name = "member"
        self.mention = "<@200>"
        self.created_at = datetime.datetime.now(datetime.timezone.utc)
        self.avatar = object()
        self.roles = []


@pytest.mark.asyncio
@pytest.mark.parametrize("remove_fails", [False, True])
async def test_approval_persists_only_after_roles_are_swapped(
    settings_database: Path,
    remove_fails: bool,
) -> None:
    restricted_role = object()
    verified_role = object()
    roles = [restricted_role]
    status_during_role_operations = []

    async def add(role, *, reason):
        status_during_role_operations.append((await repository.get_entry(100, 200))["status"])
        roles.append(role)

    async def remove(role, *, reason):
        status_during_role_operations.append((await repository.get_entry(100, 200))["status"])
        if remove_fails and role is restricted_role:
            raise RuntimeError("remove failed")
        roles.remove(role)

    member = SimpleNamespace(id=200, roles=roles, add_roles=add, remove_roles=remove)
    guild = SimpleNamespace(id=100, get_role={1: restricted_role, 2: verified_role}.get)
    verification = verification_cog.Verification(None)
    await GuildSettings.set(guild.id, VERIFICATION_RESTRICTED_ROLE_ID, 1)
    await GuildSettings.set(guild.id, VERIFICATION_VERIFIED_ROLE_ID, 2)
    await repository.set_pending(100, 200, 1)
    action = "verification_auto_approved"

    result = await verification._approve_member(guild, member, action)

    assert result is not remove_fails
    assert roles == ([restricted_role] if remove_fails else [verified_role])
    assert status_during_role_operations == ["pending"] * (3 if remove_fails else 2)
    assert (await repository.get_entry(100, 200))["status"] == ("pending" if remove_fails else "approved")
    async with aiosqlite.connect(settings_database) as db:
        async with db.execute("SELECT guild_id, user_id, action_type, reason FROM moderation_log") as cursor:
            logs = await cursor.fetchall()
    assert logs == ([] if remove_fails else [
        (100, 200, action, i18n.get_text("messages.verification_reason_approved", 100)),
    ])


@pytest.mark.asyncio
async def test_open_review_channel_cleans_up_when_message_send_fails(
    settings_database: Path,
) -> None:
    """審核訊息發送失敗時，應刪除新頻道並把建立中狀態復原。"""
    rows_at_send = []

    async def fail_to_send(**kwargs):
        rows_at_send.append(await repository.get_entry(100, 200))
        raise RuntimeError("send failed")

    review_channel = SimpleNamespace(id=300, send=fail_to_send, delete=AsyncMock())
    default_role = object()
    bot_member = object()
    member = FakeReviewMember()
    guild = SimpleNamespace(
        id=100,
        categories=[SimpleNamespace(name=verification_cog.REVIEW_CATEGORY_NAME)],
        default_role=default_role,
        me=bot_member,
        get_role=lambda role_id: None,
        create_text_channel=AsyncMock(return_value=review_channel),
    )
    await repository.set_pending(100, 200, 3)
    assert await repository.claim_review_creation(100, 200)
    verification = verification_cog.Verification(None)
    result = await verification._open_review_channel(guild, member)

    assert result is None
    review_channel.delete.assert_awaited_once()
    assert rows_at_send == [{"risk_score": 3, "status": "review_creating", "review_channel_id": 300}]
    assert await repository.get_entry(100, 200) == {
        "risk_score": 3, "status": "pending", "review_channel_id": None,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("already_claimed", [False, True])
async def test_human_check_recovers_missing_entry_with_restricted_role(
    settings_database: Path,
    already_claimed: bool,
) -> None:
    """
    Bot 離線期間加入且沒有紀錄的未驗證成員點擊按鈕時，應補上待驗證身分組與 pending 紀錄。
    """
    restricted_role = object()
    verified_role = object()
    member = FakeReviewMember()
    member.add_roles = AsyncMock(side_effect=lambda role, **kwargs: member.roles.append(role))
    channel = SimpleNamespace(id=300, mention="<#300>", send=AsyncMock(), delete=AsyncMock())
    response = SimpleNamespace(send_message=AsyncMock())
    interaction = SimpleNamespace(
        guild=SimpleNamespace(
            id=100, get_role={1: restricted_role, 2: verified_role}.get,
            default_role=object(), me=object(),
            categories=[SimpleNamespace(name=verification_cog.REVIEW_CATEGORY_NAME)],
            create_text_channel=AsyncMock(return_value=channel),
        ),
        user=member,
        response=response,
    )
    verification = verification_cog.Verification(None)
    await GuildSettings.set(interaction.guild.id, VERIFICATION_ENABLED, True)
    await GuildSettings.set(interaction.guild.id, VERIFICATION_RESTRICTED_ROLE_ID, 1)
    await GuildSettings.set(interaction.guild.id, VERIFICATION_VERIFIED_ROLE_ID, 2)
    await GuildSettings.set(interaction.guild.id, VERIFICATION_RISK_THRESHOLD, 2)
    await GuildSettings.set(interaction.guild.id, VERIFICATION_NEW_ACCOUNT_DAYS, 7)
    if already_claimed:
        # Model another click claiming the recovered row before this handler can claim it.
        async with aiosqlite.connect(settings_database) as db:
            await db.execute(
                """
                CREATE TRIGGER claim_recovered_entry AFTER INSERT ON pending_verifications
                BEGIN
                    UPDATE pending_verifications SET status = 'review_creating'
                    WHERE guild_id = NEW.guild_id AND user_id = NEW.user_id;
                END
                """
            )
            await db.commit()

    await verification._handle_human_check(interaction)

    assert member.roles == [restricted_role]
    if already_claimed:
        assert await repository.get_entry(100, 200) == {
            "risk_score": 2, "status": "review_creating", "review_channel_id": None,
        }
        interaction.guild.create_text_channel.assert_not_awaited()
        reply = i18n.get_text("messages.verify_already_processed", 100)
    else:
        assert await repository.get_entry(100, 200) == {"risk_score": 2, "status": "flagged", "review_channel_id": 300}
        reply = i18n.get_text("messages.verify_review_channel_opened", 100, channel="<#300>")
    response.send_message.assert_awaited_once_with(reply, ephemeral=True)


@pytest.mark.asyncio
async def test_human_check_preserves_unrecorded_verified_member(
    monkeypatch: pytest.MonkeyPatch,
    settings_database: Path,
) -> None:
    """
    沒有紀錄但已具已驗證身分組的成員不應被降為待驗證或重建 pending 紀錄。
    """
    restricted_role = object()
    verified_role = object()
    member = SimpleNamespace(id=200, roles=[verified_role], add_roles=AsyncMock())
    response = SimpleNamespace(send_message=AsyncMock())
    interaction = SimpleNamespace(
        guild=SimpleNamespace(id=100, get_role=lambda role_id: {1: restricted_role, 2: verified_role}.get(role_id)),
        user=member,
        response=response,
    )
    create_pending = AsyncMock()
    monkeypatch.setattr(verification_cog, "get_entry", AsyncMock(return_value=None))
    monkeypatch.setattr(verification_cog, "create_pending", create_pending)
    monkeypatch.setattr(verification_cog.i18n, "get_text", MagicMock(return_value="approved"))

    verification = object.__new__(verification_cog.Verification)
    await GuildSettings.set(interaction.guild.id, VERIFICATION_ENABLED, True)
    await GuildSettings.set(interaction.guild.id, VERIFICATION_RESTRICTED_ROLE_ID, 1)
    await GuildSettings.set(interaction.guild.id, VERIFICATION_VERIFIED_ROLE_ID, 2)

    await verification._handle_human_check(interaction)

    member.add_roles.assert_not_awaited()
    create_pending.assert_not_awaited()
    response.send_message.assert_awaited_once_with("approved", ephemeral=True)


@pytest.mark.asyncio
async def test_human_check_does_not_create_entry_when_restricted_role_addition_fails(
    monkeypatch: pytest.MonkeyPatch,
    settings_database: Path,
) -> None:
    """
    補發待驗證身分組失敗時不得建立 pending 紀錄，避免未受限制的成員被視為驗證中。
    """
    restricted_role = object()
    verified_role = object()
    member = SimpleNamespace(id=200, roles=[], add_roles=AsyncMock(side_effect=RuntimeError("role failed")))
    response = SimpleNamespace(send_message=AsyncMock())
    interaction = SimpleNamespace(
        guild=SimpleNamespace(id=100, get_role=lambda role_id: {1: restricted_role, 2: verified_role}.get(role_id)),
        user=member,
        response=response,
    )
    create_pending = AsyncMock()
    monkeypatch.setattr(verification_cog, "get_entry", AsyncMock(return_value=None))
    monkeypatch.setattr(verification_cog, "create_pending", create_pending)
    monkeypatch.setattr(verification_cog.i18n, "get_text", MagicMock(return_value="role error"))

    verification = object.__new__(verification_cog.Verification)
    await GuildSettings.set(interaction.guild.id, VERIFICATION_ENABLED, True)
    await GuildSettings.set(interaction.guild.id, VERIFICATION_RESTRICTED_ROLE_ID, 1)
    await GuildSettings.set(interaction.guild.id, VERIFICATION_VERIFIED_ROLE_ID, 2)

    await verification._handle_human_check(interaction)

    create_pending.assert_not_awaited()
    response.send_message.assert_awaited_once_with("role error", ephemeral=True)


@pytest.mark.parametrize("reviewer", ["unauthorized", "review-role", "administrator"])
async def test_rejection_persists_only_for_authorized_reviewers(
    settings_database: Path, monkeypatch: pytest.MonkeyPatch, reviewer: str,
) -> None:
    monkeypatch.setattr(interactions, "REVIEW_CHANNEL_CLOSE_DELAY_SECONDS", 0)
    role = object()
    guild = SimpleNamespace(id=100, get_role={401: role}.get, get_member=lambda user_id: None)
    await GuildSettings.set(100, VERIFICATION_REVIEW_ROLE_ID, 401)
    await repository.set_pending(100, 200, 3)
    assert await repository.claim_review_creation(100, 200)
    assert await repository.set_review_channel(100, 200, 300)
    assert await repository.complete_review_creation(100, 200, 300)
    actor = SimpleNamespace(
        id=201, mention="<@201>", guild=guild,
        roles=[role] if reviewer == "review-role" else [],
        guild_permissions=SimpleNamespace(administrator=reviewer == "administrator"),
    )
    interaction = SimpleNamespace(
        type=discord.InteractionType.component, data={"custom_id": "verify:deny:200"}, guild=guild, user=actor,
        message=SimpleNamespace(components=[], embeds=[discord.Embed()], edit=AsyncMock()),
        channel=SimpleNamespace(delete=AsyncMock()),
        response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )
    verification = verification_cog.Verification(None)

    await verification.on_interaction(interaction)

    if reviewer == "unauthorized":
        assert (await repository.get_entry(100, 200))["status"] == "flagged"
        interaction.response.send_message.assert_awaited_once_with(
            i18n.get_text("messages.verify_review_admin_only", 100), ephemeral=True,
        )
        interaction.channel.delete.assert_not_awaited()
        interaction.message.edit.assert_not_awaited()
        return

    assert (await repository.get_entry(100, 200))["status"] == "rejected"
    interaction.channel.delete.assert_awaited_once()
    disabled_view = interaction.message.edit.await_args.kwargs["view"]
    assert [button.disabled for button in disabled_view.children] == [True, True]
    later = SimpleNamespace(
        guild=guild, user=SimpleNamespace(id=200), response=SimpleNamespace(send_message=AsyncMock()),
    )
    await verification._handle_human_check(later)
    later.response.send_message.assert_awaited_once_with(i18n.get_text("messages.verify_rejected", 100), ephemeral=True)


async def test_restart_recovers_interrupted_reviews_without_touching_completed_reviews(bot_database: Path) -> None:
    interrupted = MagicMock(spec=discord.TextChannel)
    interrupted.delete = AsyncMock()
    completed = MagicMock(spec=discord.TextChannel)
    completed.delete = AsyncMock()
    bot = SimpleNamespace(get_channel={301: interrupted, 302: completed}.get, add_view=MagicMock())
    verification = verification_cog.Verification(bot)
    for user_id in (200, 201, 202):
        await repository.set_pending(100, user_id, 3)
        assert await repository.claim_review_creation(100, user_id)
    assert await repository.set_review_channel(100, 200, 301)
    assert await repository.set_review_channel(100, 201, 302)
    assert await repository.complete_review_creation(100, 201, 302)

    await verification.on_ready()
    await verification.on_ready()

    interrupted.delete.assert_awaited_once()
    completed.delete.assert_not_awaited()
    bot.add_view.assert_called_once()
    pending = {"risk_score": 3, "status": "pending", "review_channel_id": None}
    assert await repository.get_entry(100, 200) == pending
    assert await repository.get_entry(100, 202) == pending
    assert await repository.get_entry(100, 201) == {"risk_score": 3, "status": "flagged", "review_channel_id": 302}

import datetime
import logging
from functools import partial

import discord
from discord.ext import commands

from core.audit_log_repository import add_log_entry
from core.compensations import Compensations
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
from features.verification.interactions import handle_interaction
from features.verification.member_join import prepare_joining_member
from features.verification.recovery import (
    _recover_incomplete_review_creations,
    cleanup_guild_entries,
    cleanup_stale_review_channels,
)
from features.verification.repository import (
    claim_review_creation,
    complete_review_creation,
    create_pending,
    delete_entry,
    get_entry,
    reset_flagged_entry_by_channel,
    reset_review_creation,
    set_review_channel,
    set_status,
)
from features.verification.service import calculate_risk_score
from features.verification.views import VerificationButtonView, VerificationReviewView

logger = logging.getLogger(__name__)

REVIEW_CATEGORY_NAME = "驗證審核"


class Verification(commands.Cog):
    """
    新成員加入驗證系統：被動風險評分 + 簡單按鈕驗證 + 高風險帳號轉私人頻道人工審核。
    """

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._ready_initialized = False

    async def cog_load(self) -> None:
        """
        Cog 載入時向 core.lifecycle 註冊定期清理函式與伺服器移除清理函式，
        避免清理邏輯集中寫在 core 裡。
        """
        from core import lifecycle
        lifecycle.register_cleanup_handler(partial(cleanup_stale_review_channels, self.bot))
        lifecycle.register_guild_remove_handler(cleanup_guild_entries)

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """
        機器人啟動時註冊「我是人類」持久化按鈕，確保重啟後仍然可以使用。
        """
        if self._ready_initialized:
            return
        self.bot.add_view(VerificationButtonView())
        await _recover_incomplete_review_creations(self.bot)
        self._ready_initialized = True

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        await prepare_joining_member(member)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        """
        成員離開伺服器時，清除其待驗證紀錄。

        Args:
            member: 離開的成員物件
        """
        await delete_entry(member.guild.id, member.id)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        """
        審核頻道被刪除時（不論是正常結案自動刪除，還是管理員手動刪除），
        把仍卡在 flagged 狀態、指向該頻道的紀錄重置回 pending，避免之後那個人點擊按鈕時
        看到指向已不存在頻道的訊息、卡死在無法被重新評估的狀態。

        Args:
            channel: 被刪除的頻道物件
        """
        if not isinstance(channel, discord.TextChannel):
            return
        reset_count = await reset_flagged_entry_by_channel(channel.guild.id, channel.id)
        if reset_count:
            logger.info(
                "驗證審核頻道已刪除，已重置 %s 筆對應的驗證紀錄（伺服器 ID=%s，頻道 ID=%s）",
                reset_count, channel.guild.id, channel.id
            )

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction) -> None:
        await handle_interaction(interaction, self._handle_human_check, self._approve_member)

    async def _handle_human_check(self, interaction: discord.Interaction) -> None:
        """
        處理「我是人類」按鈕點擊：風險分數低則立即放行，否則開一個私人頻道轉人工審核。

        Args:
            interaction: 觸發按鈕的互動物件
        """
        guild_id = interaction.guild.id
        user_id = interaction.user.id

        entry = await get_entry(guild_id, user_id)
        if entry is None:
            if not GuildSettings.get(guild_id, VERIFICATION_ENABLED):
                await interaction.response.send_message(
                    i18n.get_text("messages.verify_no_entry_found", guild_id), ephemeral=True
                )
                return

            verified_role_id = GuildSettings.get(guild_id, VERIFICATION_VERIFIED_ROLE_ID)
            verified_role = interaction.guild.get_role(verified_role_id) if verified_role_id else None
            if verified_role is None:
                logger.error("驗證系統設定的已驗證身分組不存在：伺服器 ID=%s", guild_id)
                await interaction.response.send_message(
                    i18n.get_text("messages.verify_role_error", guild_id), ephemeral=True
                )
                return
            if verified_role in interaction.user.roles:
                await interaction.response.send_message(
                    i18n.get_text("messages.verify_already_approved", guild_id), ephemeral=True
                )
                return

            restricted_role_id = GuildSettings.get(guild_id, VERIFICATION_RESTRICTED_ROLE_ID)
            restricted_role = interaction.guild.get_role(restricted_role_id) if restricted_role_id else None
            if restricted_role is None:
                logger.error("驗證系統設定的待驗證身分組不存在：伺服器 ID=%s", guild_id)
                await interaction.response.send_message(
                    i18n.get_text("messages.verify_role_error", guild_id), ephemeral=True
                )
                return

            try:
                if restricted_role not in interaction.user.roles:
                    pending_reason = i18n.get_text("messages.verification_reason_pending", guild_id)
                    await interaction.user.add_roles(restricted_role, reason=pending_reason)
            except Exception as error:
                logger.error(f"補發待驗證身分組失敗：{error}", exc_info=True)
                await interaction.response.send_message(
                    i18n.get_text("messages.verify_role_error", guild_id), ephemeral=True
                )
                return

            try:
                new_account_days = GuildSettings.get(guild_id, VERIFICATION_NEW_ACCOUNT_DAYS)
                risk_score = calculate_risk_score(interaction.user, new_account_days)
                created_pending = await create_pending(guild_id, user_id, risk_score)
                if created_pending:
                    entry = {"risk_score": risk_score, "status": "pending", "review_channel_id": None}
                else:
                    entry = await get_entry(guild_id, user_id)
                    if entry is None:
                        raise RuntimeError("驗證紀錄建立後仍找不到資料")
            except Exception as error:
                logger.error(f"補建待驗證紀錄失敗：{error}", exc_info=True)
                await interaction.response.send_message(
                    i18n.get_text("messages.error_unknown", guild_id), ephemeral=True
                )
                return

        if entry["status"] == "approved":
            await interaction.response.send_message(
                i18n.get_text("messages.verify_already_approved", guild_id), ephemeral=True
            )
            return
        if entry["status"] == "flagged":
            review_channel_id = entry.get("review_channel_id")
            channel_mention = f"<#{review_channel_id}>" if review_channel_id else "?"
            await interaction.response.send_message(
                i18n.get_text("messages.verify_pending_review_channel", guild_id, channel=channel_mention),
                ephemeral=True
            )
            return
        if entry["status"] == "review_creating":
            await interaction.response.send_message(
                i18n.get_text("messages.verify_already_processed", guild_id), ephemeral=True
            )
            return
        if entry["status"] == "rejected":
            # 拒絕為終止狀態，不重新評估風險分數，避免被拒絕者無限重試直到自動通過
            await interaction.response.send_message(
                i18n.get_text("messages.verify_rejected", guild_id), ephemeral=True
            )
            return

        risk_threshold = GuildSettings.get(guild_id, VERIFICATION_RISK_THRESHOLD)

        if entry["risk_score"] < risk_threshold:
            approved = await self._approve_member(
                interaction.guild,
                interaction.user,
                action_type="verification_auto_approved",
            )
            message_key = "messages.verify_success" if approved else "messages.verify_role_error"
            await interaction.response.send_message(i18n.get_text(message_key, guild_id), ephemeral=True)
        else:
            if not await claim_review_creation(guild_id, user_id):
                await interaction.response.send_message(
                    i18n.get_text("messages.verify_already_processed", guild_id), ephemeral=True
                )
                return
            review_channel = await self._open_review_channel(interaction.guild, interaction.user)
            if review_channel:
                await interaction.response.send_message(
                    i18n.get_text("messages.verify_review_channel_opened", guild_id, channel=review_channel.mention),
                    ephemeral=True
                )
            else:
                await interaction.response.send_message(
                    i18n.get_text("messages.error_unknown", guild_id), ephemeral=True
                )

    async def _approve_member(
        self, guild: discord.Guild, member: discord.Member, action_type: str
    ) -> bool:
        """
        將成員從待驗證身分組轉為已驗證身分組。只有身分組操作完整成功後，
        才會更新驗證狀態與稽核紀錄；部分成功時會嘗試回復本次變更。

        Args:
            guild: 伺服器物件
            member: 要放行的成員物件
            action_type: 寫入稽核紀錄的動作類型

        Returns:
            True 表示身分組與驗證狀態皆處理完成；稽核紀錄失敗會另外記錄錯誤
        """
        restricted_role_id = GuildSettings.get(guild.id, VERIFICATION_RESTRICTED_ROLE_ID)
        verified_role_id = GuildSettings.get(guild.id, VERIFICATION_VERIFIED_ROLE_ID)
        approved_reason = i18n.get_text("messages.verification_reason_approved", guild.id)

        verified_role = guild.get_role(verified_role_id) if verified_role_id else None
        restricted_role = guild.get_role(restricted_role_id) if restricted_role_id else None
        if verified_role is None or restricted_role is None:
            logger.error(
                "驗證通過所需身分組不存在：伺服器 ID=%s，使用者 ID=%s",
                guild.id,
                member.id,
            )
            return False

        undo = Compensations(logger)
        try:
            if verified_role not in member.roles:
                await member.add_roles(verified_role, reason=approved_reason)
                undo.defer(
                    "回復已驗證身分組失敗", member.remove_roles, verified_role,
                    reason="驗證核准失敗，回復已驗證身分組",
                )
            if restricted_role in member.roles:
                await member.remove_roles(restricted_role, reason=approved_reason)
                undo.defer(
                    "回復待驗證身分組失敗", member.add_roles, restricted_role,
                    reason="驗證核准失敗，回復待驗證身分組",
                )
        except Exception as error:
            logger.error(f"驗證通過後身分組調整失敗：{error}", exc_info=True)
            await undo.rollback()
            return False

        try:
            await set_status(guild.id, member.id, "approved")
        except Exception as error:
            logger.error(f"更新驗證通過狀態失敗：{error}", exc_info=True)
            await undo.rollback()
            return False

        try:
            await add_log_entry(guild.id, member.id, action_type, approved_reason)
        except Exception as error:
            logger.error(f"寫入驗證通過稽核紀錄失敗：{error}", exc_info=True)
        return True

    async def _open_review_channel(
        self, guild: discord.Guild, member: discord.Member
    ) -> discord.TextChannel | None:
        """
        為高風險成員建立一個私人審核頻道（只有當事人與機器人看得到），附上審核用的通過/拒絕按鈕。

        Args:
            guild: 伺服器物件
            member: 待審核的成員物件

        Returns:
            建立好的審核頻道；若建立失敗則回傳 None
        """
        category = discord.utils.get(guild.categories, name=REVIEW_CATEGORY_NAME)
        if category is None:
            try:
                category = await guild.create_category(REVIEW_CATEGORY_NAME)
            except Exception as error:
                logger.error(f"建立驗證審核分類失敗：{error}", exc_info=True)
                category = None

        channel_name = f"verify-{member.name}".replace(" ", "-").lower()
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            member: discord.PermissionOverwrite(view_channel=True, send_messages=True),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True),
        }
        review_role_id = GuildSettings.get(guild.id, VERIFICATION_REVIEW_ROLE_ID)
        if review_role_id:
            review_role = guild.get_role(review_role_id)
            if review_role:
                overwrites[review_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True)

        undo = Compensations(logger)
        # The caller has already claimed the review record.
        undo.defer("回復驗證審核建立狀態失敗", reset_review_creation, guild.id, member.id)
        try:
            review_channel = await guild.create_text_channel(
                channel_name, category=category, overwrites=overwrites
            )
            undo.defer("清理建立失敗的驗證審核頻道失敗", review_channel.delete)
            if not await set_review_channel(guild.id, member.id, review_channel.id):
                raise RuntimeError("驗證紀錄已不在建立審核頻道狀態")
        except Exception as error:
            logger.error(f"建立驗證審核頻道失敗：{error}", exc_info=True)
            await undo.rollback()
            return None

        account_age_days = (datetime.datetime.now(datetime.timezone.utc) - member.created_at).days
        embed = discord.Embed(
            title=i18n.get_text("messages.verification_review_title", guild.id),
            description=i18n.get_text(
                "messages.verification_review_desc", guild.id,
                user=member.mention, user_tag=str(member), days=account_age_days
            ),
            color=discord.Color.gold()
        )

        view = VerificationReviewView(guild.id, member.id)
        try:
            await review_channel.send(content=member.mention, embed=embed, view=view)
        except Exception as error:
            logger.error(f"發送驗證審核請求失敗：{error}", exc_info=True)
            await undo.rollback()
            return None

        try:
            review_creation_completed = await complete_review_creation(
                guild.id, member.id, review_channel.id
            )
        except Exception as error:
            logger.error(f"完成驗證審核頻道狀態失敗：{error}", exc_info=True)
            review_creation_completed = False

        if not review_creation_completed:
            logger.error(
                "驗證審核頻道未能轉為等待審核狀態：伺服器 ID=%s，使用者 ID=%s，頻道 ID=%s",
                guild.id,
                member.id,
                review_channel.id,
            )
            await undo.rollback()
            return None

        return review_channel


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Verification(bot))

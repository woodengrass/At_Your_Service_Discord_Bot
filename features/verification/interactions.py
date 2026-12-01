import asyncio
import logging
from collections.abc import Awaitable, Callable

import discord

from core.audit_log_repository import add_log_entry
from core.guild_setting_definitions import VERIFICATION_REVIEW_ROLE_ID
from core.guild_settings import GuildSettings
from core.i18n import i18n
from features.verification.repository import set_status
from features.verification.views import HUMAN_CHECK_CUSTOM_ID, VerificationReviewView

logger = logging.getLogger(__name__)
REVIEW_CHANNEL_CLOSE_DELAY_SECONDS = 10


async def handle_interaction(
    interaction: discord.Interaction,
    human_check: Callable[[discord.Interaction], Awaitable[None]],
    approve_member: Callable[[discord.Guild, discord.Member, str], Awaitable[bool]],
) -> None:
    """
    監聽「我是人類」按鈕與管理員審核按鈕的互動。

    Args:
        interaction: 互動物件
    """
    if interaction.type != discord.InteractionType.component:
        return
    custom_id = interaction.data.get("custom_id", "")
    if not custom_id.startswith("verify:"):
        return

    if custom_id == HUMAN_CHECK_CUSTOM_ID:
        await human_check(interaction)
        return

    parts = custom_id.split(":")
    if len(parts) != 3:
        return
    action, user_id_str = parts[1], parts[2]

    # 競爭條件檢查：按鈕已停用代表已經有其他管理員處理過了
    if interaction.message and interaction.message.components:
        first_component = interaction.message.components[0].children[0]
        if first_component.disabled:
            await interaction.response.send_message(
                i18n.get_text("messages.verify_already_processed", interaction.guild.id), ephemeral=True
            )
            return

    await _handle_review_action(interaction, action, int(user_id_str), approve_member)


def _can_review(member: discord.Member) -> bool:
    """
    判斷成員是否有權限執行審核動作：擁有伺服器管理員權限，或身上有設定好的審核人員身分組。

    Args:
        member: 觸發審核動作的成員物件

    Returns:
        True 代表該成員可以執行審核動作
    """
    if member.guild_permissions.administrator:
        return True
    review_role_id = GuildSettings.get(member.guild.id, VERIFICATION_REVIEW_ROLE_ID)
    if not review_role_id:
        return False
    review_role = member.guild.get_role(review_role_id)
    return review_role is not None and review_role in member.roles

async def _handle_review_action(
    interaction: discord.Interaction,
    action: str,
    user_id: int,
    approve_member: Callable[[discord.Guild, discord.Member, str], Awaitable[bool]],
) -> None:
    """
    處理管理員審核的通過/拒絕動作，並在完成後關閉私人審核頻道。

    Args:
        interaction: 觸發審核的互動物件
        action: "approve" 或 "deny"
        user_id: 被審核的使用者 ID
    """
    if not _can_review(interaction.user):
        admin_only_message = i18n.get_text("messages.verify_review_admin_only", interaction.guild.id)
        await interaction.response.send_message(admin_only_message, ephemeral=True)
        return

    await interaction.response.defer()
    guild = interaction.guild

    member = guild.get_member(user_id)

    if action == "approve" and member:
        approved = await approve_member(guild, member, "verification_manual_approved")
        if not approved:
            await interaction.followup.send(
                i18n.get_text("messages.verify_role_error", guild.id), ephemeral=True
            )
            return
        status_text = i18n.get_text("messages.verify_approved", guild.id, admin=interaction.user.mention)
    elif action == "deny":
        await set_status(guild.id, user_id, "rejected")
        await add_log_entry(guild.id, user_id, "verification_manual_denied", f"審核人：{interaction.user}")
        status_text = i18n.get_text("messages.verify_denied", guild.id, admin=interaction.user.mention)
    else:
        status_text = i18n.get_text("messages.verify_member_not_found", guild.id)

    embed = interaction.message.embeds[0]
    embed.add_field(name=i18n.get_text("labels.status", guild.id), value=status_text, inline=False)

    disabled_view = VerificationReviewView(guild.id, user_id)
    for item in disabled_view.children:
        item.disabled = True

    await interaction.message.edit(embed=embed, view=disabled_view)

    closing_message = i18n.get_text("messages.verification_review_closing", guild.id)
    await interaction.followup.send(closing_message)
    await asyncio.sleep(REVIEW_CHANNEL_CLOSE_DELAY_SECONDS)
    try:
        await interaction.channel.delete()
    except Exception as error:
        logger.error(f"關閉驗證審核頻道失敗：{error}", exc_info=True)

import logging

import discord

from core.guild_setting_definitions import (
    VERIFICATION_ENABLED,
    VERIFICATION_NEW_ACCOUNT_DAYS,
    VERIFICATION_RESTRICTED_ROLE_ID,
)
from core.guild_settings import GuildSettings
from core.i18n import i18n
from features.verification.repository import set_pending
from features.verification.service import calculate_risk_score

logger = logging.getLogger(__name__)


async def prepare_joining_member(member: discord.Member) -> None:
    """
    新成員加入時，若已啟用驗證系統則指派待驗證身分組並計算風險分數。

    Args:
        member: 加入的成員物件
    """
    guild_id = member.guild.id
    if not GuildSettings.get(guild_id, VERIFICATION_ENABLED):
        return

    restricted_role_id = GuildSettings.get(guild_id, VERIFICATION_RESTRICTED_ROLE_ID)
    if not restricted_role_id:
        return

    restricted_role = member.guild.get_role(restricted_role_id)
    if not restricted_role:
        logger.warning("驗證系統設定的待驗證身分組已不存在：伺服器 ID=%s", member.guild.id)
        return

    try:
        pending_reason = i18n.get_text("messages.verification_reason_pending", member.guild.id)
        await member.add_roles(restricted_role, reason=pending_reason)
    except Exception as error:
        logger.error(f"指派待驗證身分組失敗：{error}", exc_info=True)
        return

    new_account_days = GuildSettings.get(guild_id, VERIFICATION_NEW_ACCOUNT_DAYS)
    risk_score = calculate_risk_score(member, new_account_days)
    await set_pending(member.guild.id, member.id, risk_score)

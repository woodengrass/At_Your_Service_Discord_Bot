import datetime
import logging

import discord

from core.i18n import i18n
from features.custom_panels.views import VerifyControlView

logger = logging.getLogger(__name__)


async def _resolve_guild_channel(guild: discord.Guild, channel_id: int) -> discord.abc.GuildChannel | None:
    """
    優先從 guild 快取取得頻道，找不到時向 Discord API 查詢。

    Args:
        guild: 頻道所屬伺服器
        channel_id: 欲取得的頻道 ID

    Returns:
        找到的 guild 頻道；頻道不存在時回傳 None
    """
    channel = guild.get_channel(channel_id)
    if channel is not None:
        return channel
    return await guild.fetch_channel(channel_id)


async def submit_form_log(interaction: discord.Interaction, config: dict, content: str) -> None:
    """
    將表單提交內容整理為 Embed 並發送至設定的紀錄頻道，若為身分組申請則附上審核按鈕。

    Args:
        interaction: 觸發表單提交的互動物件
        config: 該按鈕的設定內容
        content: 使用者填寫的表單內容
    """
    try:
        log_channel_id = config.get("log_channel_id")
        button_type = config.get("type")
        guild_id = interaction.guild.id

        if not log_channel_id:
            error_message = i18n.get_text("messages.error_log_channel_not_configured", guild_id)
            await interaction.followup.send(error_message, ephemeral=True)
            return

        try:
            log_channel = await _resolve_guild_channel(interaction.guild, log_channel_id)
        except Exception as e:
            logger.error(f"取得紀錄頻道失敗：{e}", exc_info=True)
            error_message = i18n.get_text("messages.error_log_channel_not_found", guild_id)
            await interaction.followup.send(error_message, ephemeral=True)
            return

        if log_channel is None:
            error_message = i18n.get_text("messages.error_log_channel_not_found", guild_id)
            await interaction.followup.send(error_message, ephemeral=True)
            return

        # 使用 Discord Timestamp (<t:timestamp:f>)，這會自動轉換為使用者的當地時間，而不是伺服器時間
        timestamp_code = f"<t:{int(datetime.datetime.now().timestamp())}:f>"

        if button_type == 4:
            title_key = "messages.log_title_apply"
            color = discord.Color.gold()
        else:
            title_key = "messages.log_title_form"
            color = discord.Color.blue()

        description = i18n.get_text("messages.verify_log_desc", guild_id,
                                     user=interaction.user.mention,
                                     time=timestamp_code,
                                     content=content)

        embed = discord.Embed(
            title=i18n.get_text(title_key, guild_id),
            description=description,
            color=color
        )

        view = None
        if button_type == 4:
            role_id = config.get("approve_role_id")
            notify_channel_id = config.get("notify_channel_id")

            role = interaction.guild.get_role(role_id) if role_id else None
            role_text = role.mention if role else i18n.get_text("labels.unknown_role", guild_id)
            embed.add_field(name=i18n.get_text("labels.target_role", guild_id), value=role_text, inline=False)

            view = VerifyControlView(guild_id, interaction.user.id, role_id, notify_channel_id)

        await log_channel.send(embed=embed, view=view)
        await interaction.followup.send(i18n.get_text("messages.panel_form_submitted", guild_id), ephemeral=True)

    except Exception as e:
        logger.error(f"處理表單提交失敗：{e}", exc_info=True)
        error_message = i18n.get_text("messages.error_unknown", interaction.guild.id)
        await interaction.followup.send(error_message, ephemeral=True)


async def handle_review_interaction(interaction: discord.Interaction) -> None:
    """
    監聽審核通過/拒絕按鈕的互動，處理身分組給予並通知申請人。

    Args:
        interaction: 觸發的互動物件
    """
    if interaction.type != discord.InteractionType.component:
        return
    custom_id = interaction.data.get("custom_id", "")
    if not custom_id.startswith("v:"):
        return

    # 競爭條件檢查 (Concurrency Check)
    # 如果該訊息的按鈕已經被停用 (Disabled)，代表已經有其他管理員處理過了
    # 這可以防止兩個管理員同時點擊造成的重複操作
    if interaction.message and interaction.message.components:
        # 檢查第一個 Row 的第一個 Component 是否為 Disabled
        first_component = interaction.message.components[0].children[0]
        if first_component.disabled:
            already_processed_message = i18n.get_text("messages.verify_already_processed", interaction.guild.id)
            await interaction.response.send_message(already_processed_message, ephemeral=True)
            return

    if not interaction.user.guild_permissions.administrator:
        admin_only_message = i18n.get_text("messages.verify_review_admin_only", interaction.guild.id)
        await interaction.response.send_message(admin_only_message, ephemeral=True)
        return

    await interaction.response.defer()

    try:
        parts = custom_id.split(":")
        action = parts[1]
        user_id = int(parts[2])
        role_id = int(parts[3])
        notify_channel_id = int(parts[4])

        guild = interaction.guild
        admin = interaction.user

        # 安全地取得成員資料
        member = guild.get_member(user_id)
        if not member:
            try:
                member = await guild.fetch_member(user_id)
            except Exception as e:
                logger.warning(f"取得成員資料失敗，可能已離開伺服器：{e}")
                member = None

        role = guild.get_role(role_id) if role_id > 0 else None
        notify_result = ""

        if action == "ok":
            if member and role:
                try:
                    await member.add_roles(role, reason=f"Approved by {admin.name}")
                except discord.Forbidden:
                    await interaction.followup.send(i18n.get_text("messages.verify_role_error", guild.id),
                                                    ephemeral=True)
                    return

            notify_result = await _send_notification(guild, member, notify_channel_id, action="approve",
                                                            role=role, admin=admin)

            await _update_log_message(interaction, discord.Color.green(),
                                           i18n.get_text("messages.verify_approved", guild.id, admin=admin.mention),
                                           notify_result, user_id, role_id, notify_channel_id)

        elif action == "no":
            notify_result = await _send_notification(guild, member, notify_channel_id, action="deny",
                                                            role=role, admin=admin)

            await _update_log_message(interaction, discord.Color.red(),
                                           i18n.get_text("messages.verify_denied", guild.id, admin=admin.mention),
                                           notify_result, user_id, role_id, notify_channel_id)

    except Exception as e:
        logger.error(f"處理審核按鈕動作失敗：{e}", exc_info=True)
        error_message = i18n.get_text("messages.error_unknown", interaction.guild.id)
        await interaction.followup.send(error_message, ephemeral=True)


async def _update_log_message(
    interaction: discord.Interaction,
    color: discord.Color,
    status_text: str,
    notify_result: str,
    user_id: int,
    role_id: int,
    notify_channel_id: int
) -> None:
    """
    更新審核紀錄訊息的狀態欄位，並停用審核按鈕。

    Args:
        interaction: 觸發審核動作的互動物件
        color: 更新後 Embed 的顏色
        status_text: 審核結果文字
        notify_result: 通知申請人的結果文字
        user_id: 申請人使用者 ID
        role_id: 申請的身分組 ID
        notify_channel_id: 通知頻道 ID
    """
    embed = interaction.message.embeds[0]
    embed.color = color

    # 安全移除舊狀態，保留其他欄位 (如 Target Role)
    status_label = i18n.get_text("labels.status", interaction.guild.id)
    remaining_fields = [field for field in embed.fields if field.name != status_label]
    embed.clear_fields()
    for field in remaining_fields:
        embed.add_field(name=field.name, value=field.value, inline=field.inline)

    embed.add_field(name=status_label, value=f"{status_text}\n{notify_result}", inline=False)

    # 停用按鈕
    disabled_view = VerifyControlView(interaction.guild.id, user_id, role_id, notify_channel_id)
    for item in disabled_view.children:
        item.disabled = True

    await interaction.message.edit(embed=embed, view=disabled_view)


async def _send_notification(
    guild: discord.Guild,
    member: discord.Member | None,
    notify_channel_id: int,
    action: str,
    role: discord.Role | None,
    admin: discord.Member
) -> str:
    """
    將審核結果通知申請人，優先發送至指定頻道，若無頻道則嘗試私訊。

    Args:
        guild: 伺服器物件
        member: 申請人成員物件，若已離開伺服器則為 None
        notify_channel_id: 通知頻道 ID，0 表示未設定
        action: 審核結果，"approve" 或 "deny"
        role: 申請的身分組物件
        admin: 執行審核的管理員

    Returns:
        說明通知結果的文字（已發送至頻道、已私訊或發送失敗）
    """
    if not member:
        return i18n.get_text("messages.notify_status_user_left", guild.id)

    role_name = role.name if role else i18n.get_text("labels.unknown_role", guild.id)
    # 通知訊息也使用 Discord Timestamp
    timestamp_code = f"<t:{int(datetime.datetime.now().timestamp())}:f>"

    if action == "approve":
        color = discord.Color.green()
        result_text = i18n.get_text("messages.notify_status_approved", guild.id)
    else:
        color = discord.Color.red()
        result_text = i18n.get_text("messages.notify_status_denied", guild.id)

    embed_title = i18n.get_text("messages.notify_title_result", guild.id, role=role_name)
    embed = discord.Embed(title=embed_title, color=color)

    embed.add_field(name=i18n.get_text("messages.notify_label_result", guild.id), value=result_text, inline=False)
    embed.add_field(name=i18n.get_text("messages.notify_label_time", guild.id), value=timestamp_code, inline=False)
    embed.add_field(name=i18n.get_text("messages.notify_label_reviewer", guild.id), value=admin.mention,
                    inline=False)

    sent_channel = False
    sent_dm = False

    if notify_channel_id > 0:
        try:
            notify_channel = await _resolve_guild_channel(guild, notify_channel_id)
        except Exception as e:
            logger.error(f"取得通知頻道失敗：{e}", exc_info=True)
            notify_channel = None

        if notify_channel:
            try:
                await notify_channel.send(content=member.mention, embed=embed)
                sent_channel = True
            except Exception as e:
                logger.error(f"發送審核通知至頻道失敗：{e}", exc_info=True)

    if not sent_channel:
        try:
            footer_text = i18n.get_text("messages.notify_footer", guild.id, guild=guild.name)
            embed.set_footer(text=footer_text)
            await member.send(content=member.mention, embed=embed)
            sent_dm = True
        except Exception as e:
            logger.warning(f"私訊通知申請人失敗，可能已關閉私訊：{e}")

    if sent_channel:
        return i18n.get_text("messages.notify_status_sent_channel", guild.id, channel=f"<#{notify_channel_id}>")
    elif sent_dm:
        return i18n.get_text("messages.notify_status_sent_dm", guild.id)
    else:
        return i18n.get_text("messages.notify_status_failed", guild.id)

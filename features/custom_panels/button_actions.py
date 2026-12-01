import logging

import discord

from core.i18n import i18n
from features.custom_panels.views import PanelInputModal

logger = logging.getLogger(__name__)


async def handle_panel_click(interaction: discord.Interaction, config: dict) -> None:
    """
    依按鈕類型執行對應行為：切換身分組、顯示隱藏訊息，或開啟表單/審核 Modal。

    Args:
        interaction: 觸發按鈕點擊的互動物件
        config: 該按鈕的設定內容
    """
    try:
        button_type = config.get("type")
        guild_id = interaction.guild.id

        # Type 1: 給予/移除身分組 (API 優化版)
        if button_type == 1:
            await interaction.response.defer(ephemeral=True)
            role_ids = config.get("role_ids", [])
            if not isinstance(role_ids, list):
                role_ids = [role_ids]

            member = interaction.user
            roles_to_add = []
            roles_to_remove = []
            added_names = []
            removed_names = []

            # 先分類，不直接呼叫 API
            for role_id in role_ids:
                role = interaction.guild.get_role(role_id)
                if not role:
                    continue

                if role in member.roles:
                    roles_to_remove.append(role)
                    removed_names.append(role.name)
                else:
                    roles_to_add.append(role)
                    added_names.append(role.name)

            # 批次處理 API 請求 (減少等待時間與 Rate Limit 風險)
            try:
                if roles_to_add:
                    await member.add_roles(*roles_to_add, reason="Panel Button Click")
                if roles_to_remove:
                    await member.remove_roles(*roles_to_remove, reason="Panel Button Click")
            except discord.Forbidden:
                await interaction.followup.send(i18n.get_text("messages.panel_role_error", guild_id),
                                                ephemeral=True)
                return

            result_message = ""
            if added_names:
                result_message += i18n.get_text("messages.panel_role_added", guild_id,
                                                 role=", ".join(added_names)) + "\n"
            if removed_names:
                result_message += i18n.get_text("messages.panel_role_removed", guild_id,
                                                 role=", ".join(removed_names))
            no_changes_message = i18n.get_text("messages.panel_no_changes", guild_id)
            await interaction.followup.send(result_message or no_changes_message, ephemeral=True)

        # Type 2: 隱藏訊息
        elif button_type == 2:
            content = config.get("content", "No content.")
            embed = discord.Embed(description=content, color=discord.Color.purple())
            await interaction.response.send_message(embed=embed, ephemeral=True)

        # Type 3 & 4: 表單 / 審核
        elif button_type in [3, 4]:
            if button_type == 4:
                role_id = config.get("approve_role_id")
                if role_id:
                    role = interaction.guild.get_role(role_id)
                    # 檢查：如果用戶已有身分組，直接阻止提交
                    if role and role in interaction.user.roles:
                        await interaction.response.send_message(
                            i18n.get_text("messages.verify_already_has_role", guild_id), ephemeral=True)
                        return

            modal_title = config.get("modal_title", "Form") or "Form"
            input_label = config.get("input_label", "Input:") or "Input"

            # 呼叫 Modal
            modal = PanelInputModal(modal_title, input_label, guild_id, config)
            await interaction.response.send_modal(modal)

    except Exception as error:
        logger.error(f"處理面板按鈕點擊失敗：{error}", exc_info=True)
        if not interaction.response.is_done():
            error_message = i18n.get_text("messages.error_button_execution", interaction.guild.id)
            await interaction.response.send_message(error_message, ephemeral=True)

import asyncio
import datetime
import logging
from contextlib import suppress
from weakref import WeakValueDictionary

import discord
from discord.ext import commands
from discord.ui import View

from core.compensations import Compensations
from core.i18n import i18n
from features.tickets.service import TicketStore
from features.tickets.transcript import export_ticket_transcript

logger = logging.getLogger(__name__)
_ticket_creation_locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()


class TicketControlView(View):
    """
    客服單控制面板，提供關閉、刪除頻道與匯出聊天紀錄三個按鈕。
    此 View 為無狀態設計，不需要傳入參數即可初始化，可套用於所有客服單。
    """

    def __init__(self, guild_id: int = 0) -> None:
        super().__init__(timeout=None)
        label_keys = ("ui.ticket_close", "ui.ticket_delete", "ui.ticket_transcript")
        for item, label_key in zip(self.children, label_keys, strict=True):
            if isinstance(item, discord.ui.Button):
                item.label = i18n.get_text(label_key, guild_id)

    # 1. 關閉客服單
    @discord.ui.button(label=None, style=discord.ButtonStyle.secondary, custom_id="ticket_cmd:close")
    async def close_ticket(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        # 權限檢查
        if not interaction.user.guild_permissions.administrator:
            admin_only_message = i18n.get_text("messages.ticket_admin_only_close", interaction.guild.id)
            await interaction.response.send_message(admin_only_message, ephemeral=True)
            return

        await interaction.response.defer()

        # 嘗試鎖定擁有者的權限
        owner_id = TicketStore.get_ticket_owner_id(interaction.guild.id, interaction.channel.id)
        if owner_id:
            owner = interaction.guild.get_member(owner_id)
            if owner:
                try:
                    await interaction.channel.set_permissions(owner, send_messages=False)
                except discord.NotFound:
                    logger.info("客服單擁有者已離開伺服器，略過鎖定權限。")

        # 從資料庫移除 (視為已結案)
        await TicketStore.remove_ticket(interaction.guild.id, interaction.channel.id)

        closed_message = i18n.get_text("messages.ticket_closed", interaction.guild.id)
        await interaction.followup.send(closed_message)

        # 停用按鈕避免重複操作
        self.children[0].disabled = True  # Close
        await interaction.message.edit(view=self)

    # 2. 刪除頻道
    @discord.ui.button(label=None, style=discord.ButtonStyle.danger, custom_id="ticket_cmd:delete")
    async def delete_ticket(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if not interaction.user.guild_permissions.administrator:
            admin_only_message = i18n.get_text("messages.ticket_admin_only_delete", interaction.guild.id)
            await interaction.response.send_message(admin_only_message, ephemeral=True)
            return

        deleting_message = i18n.get_text("messages.ticket_deleting", interaction.guild.id)
        await interaction.response.send_message(deleting_message, ephemeral=True)

        await TicketStore.remove_ticket(interaction.guild.id, interaction.channel.id)

        try:
            await interaction.channel.delete()
        except discord.NotFound:
            logger.info("客服單頻道已不存在，略過刪除。")

    # 3. 匯出紀錄 (Transcript)
    @discord.ui.button(label=None, style=discord.ButtonStyle.primary,
                       custom_id="ticket_cmd:transcript")
    async def export_transcript(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        """
        匯出有限範圍的客服單聊天紀錄，並依 Discord 上傳大小分割檔案。

        Args:
            interaction: 觸發匯出的互動物件
            button: 被點擊的按鈕
        """
        owner_id = TicketStore.get_ticket_owner_id(interaction.guild.id, interaction.channel.id)
        is_allowed = interaction.user.guild_permissions.administrator or interaction.user.id == owner_id
        if not is_allowed:
            await interaction.response.send_message(
                i18n.get_text("messages.ticket_transcript_permission_denied", interaction.guild.id), ephemeral=True
            )
            return

        await export_ticket_transcript(interaction)


class TicketOpenButton(View):
    """
    開單按鈕 View，需保留 reason 等參數，因此每個面板皆需個別建立實例。
    """

    def __init__(self, bot: commands.Bot, label_text: str, guild_id: int | None = None) -> None:
        super().__init__(timeout=None)
        self.label_text = label_text
        language_guild_id = guild_id if guild_id is not None else 0
        for item in self.children:
            if isinstance(item, discord.ui.Button):
                item.label = i18n.get_text("ui.ticket_create", language_guild_id)

    @discord.ui.button(label=None, style=discord.ButtonStyle.success, custom_id="open_ticket")
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        guild = interaction.guild
        await interaction.response.defer(ephemeral=True, thinking=True)

        try:
            lock = _ticket_creation_locks.setdefault(guild.id, asyncio.Lock())
            async with lock:
                ticket_channel = await self._create_ticket(guild, interaction.user)
        except Exception:
            logger.exception("建立客服單失敗（伺服器 ID=%s）", guild.id)
            reply = i18n.get_text("messages.ticket_channel_create_failed", guild.id)
        else:
            reply = i18n.get_text("messages.ticket_created_msg", guild.id, channel=ticket_channel.mention)

        try:
            await interaction.edit_original_response(content=reply)
        except Exception:
            logger.exception("無法編輯建立客服單的回覆（伺服器 ID=%s）", guild.id)
            await interaction.followup.send(reply, ephemeral=True)

    async def _create_ticket(self, guild: discord.Guild, user: discord.Member) -> discord.TextChannel:
        category = discord.utils.get(guild.categories, name="客服單")
        ticket_channel = None
        ticket_channel_deleted = False
        channel_name = f"ticket-{user.name}".replace(" ", "-").lower()
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            user: discord.PermissionOverwrite(view_channel=True, send_messages=True),
            guild.me: discord.PermissionOverwrite(view_channel=True),
        }

        async def delete_created_category() -> None:
            if ticket_channel is not None and not ticket_channel_deleted:
                return
            # Deleted channels may still be cached while Discord delivers the gateway event.
            if not any(ticket_channel is None or channel.id != ticket_channel.id for channel in category.channels):
                await category.delete()

        async def delete_created_channel() -> None:
            nonlocal ticket_channel_deleted
            with suppress(discord.NotFound):
                await ticket_channel.delete()
            ticket_channel_deleted = True

        undo = Compensations(logger)
        try:
            if category is None:
                category = await guild.create_category("客服單")
                undo.defer(f"清理未完成的客服單分類失敗（伺服器 ID={guild.id}）", delete_created_category)
            ticket_channel = await guild.create_text_channel(
                channel_name,
                category=category,
                overwrites=overwrites
            )
            undo.defer(f"清理未完成的客服單頻道失敗（伺服器 ID={guild.id}）", delete_created_channel)
            embed = discord.Embed(
                title=i18n.get_text("messages.ticket_created_title", guild.id),
                description=i18n.get_text(
                    "messages.ticket_created_desc", guild.id, user=user.mention, reason=self.label_text
                ),
                color=discord.Color.green(),
                timestamp=datetime.datetime.now(datetime.timezone.utc),
            )
            ticket_message = await ticket_channel.send(embed=embed)
            await ticket_message.pin()
            # Cancellation can interrupt the waiter while SQLite commits the ticket.
            undo.defer("清理未完成的客服單記錄失敗", TicketStore.remove_ticket, guild.id, ticket_channel.id)
            await TicketStore.add_ticket(
                guild.id,
                {
                    "message_id": ticket_message.id,
                    "channel_id": ticket_channel.id,
                    "user_id": user.id,
                    "reason": self.label_text,
                    "active": True,
                },
            )
            await ticket_message.edit(view=TicketControlView(guild.id))
        except (Exception, asyncio.CancelledError):
            await undo.rollback()
            raise

        return ticket_channel

import asyncio
import datetime
import io  # 使用記憶體串流，不寫入硬碟
import logging
from contextlib import suppress
from weakref import WeakValueDictionary

import discord
from discord import app_commands
from discord.app_commands import locale_str
from discord.ext import commands
from discord.ui import View

from core.compensations import Compensations
from core.i18n import i18n
from features.tickets.repository import TicketStore

logger = logging.getLogger(__name__)

TRANSCRIPT_MESSAGE_LIMIT = 5000
TRANSCRIPT_FILE_MAX_BYTES = 7_500_000
_ticket_creation_locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()


async def remove_ticket(guild_id: int, channel_id: int) -> None:
    """
    從資料庫移除指定的客服單紀錄。

    Args:
        guild_id: 伺服器 ID
        channel_id: 客服單頻道 ID
    """
    await TicketStore.remove_ticket(guild_id, channel_id)


def get_ticket_owner_id(guild_id: int, channel_id: int) -> int | None:
    """
    取得指定客服單頻道的擁有者 ID。

    Args:
        guild_id: 伺服器 ID
        channel_id: 客服單頻道 ID

    Returns:
        擁有者的使用者 ID；若找不到對應紀錄則回傳 None
    """
    data = TicketStore.data
    guild_id_str = str(guild_id)
    if guild_id_str in data:
        for ticket in data[guild_id_str].get("tickets", []):
            if ticket["channel_id"] == channel_id:
                return ticket["user_id"]
    return None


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
        owner_id = get_ticket_owner_id(interaction.guild.id, interaction.channel.id)
        if owner_id:
            owner = interaction.guild.get_member(owner_id)
            if owner:
                try:
                    await interaction.channel.set_permissions(owner, send_messages=False)
                except discord.NotFound:
                    logger.info("客服單擁有者已離開伺服器，略過鎖定權限。")

        # 從資料庫移除 (視為已結案)
        await remove_ticket(interaction.guild.id, interaction.channel.id)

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

        await remove_ticket(interaction.guild.id, interaction.channel.id)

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
        owner_id = get_ticket_owner_id(interaction.guild.id, interaction.channel.id)
        is_allowed = interaction.user.guild_permissions.administrator or interaction.user.id == owner_id
        if not is_allowed:
            await interaction.response.send_message(
                i18n.get_text("messages.ticket_transcript_permission_denied", interaction.guild.id), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        file_buffers: list[io.BytesIO] = []
        transcript_lines: list[bytes] = []
        exported_count = 0
        try:
            async for message in interaction.channel.history(limit=TRANSCRIPT_MESSAGE_LIMIT):
                if not message.content:
                    continue
                timestamp = message.created_at.strftime("%Y-%m-%d %H:%M:%S")
                line = f"[{timestamp}] {message.author.name}: {message.content}\n".encode("utf-8")
                transcript_lines.append(line)
                exported_count += 1
                if exported_count % 500 == 0:
                    await interaction.edit_original_response(
                        content=i18n.get_text(
                            "messages.export_progress", interaction.guild.id, count=exported_count
                        )
                    )

            if not transcript_lines:
                await interaction.edit_original_response(
                    content=i18n.get_text("messages.ticket_transcript_empty", interaction.guild.id)
                )
                return

            current_buffer = io.BytesIO()
            for line in reversed(transcript_lines):
                if current_buffer.tell() and current_buffer.tell() + len(line) > TRANSCRIPT_FILE_MAX_BYTES:
                    current_buffer.seek(0)
                    file_buffers.append(current_buffer)
                    current_buffer = io.BytesIO()
                current_buffer.write(line)
            current_buffer.seek(0)
            file_buffers.append(current_buffer)

            files = [
                discord.File(
                    file_buffer,
                    filename=f"transcript-{interaction.channel.name}-{index}.txt",
                )
                for index, file_buffer in enumerate(file_buffers, start=1)
            ]
            transcript_message = i18n.get_text("messages.ticket_transcript", interaction.guild.id)
            await interaction.followup.send(content=transcript_message, files=files, ephemeral=True)
            await interaction.edit_original_response(content=transcript_message)
        except Exception as error:
            logger.error(f"匯出客服單聊天紀錄失敗：{error}", exc_info=True)
            await interaction.edit_original_response(
                content=i18n.get_text("messages.ticket_transcript_failed", interaction.guild.id)
            )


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


class TicketSystem(commands.Cog):
    """
    監聽頻道刪除與訊息刪除事件，自動清理已失效的客服單與面板紀錄，
    並在載入時註冊客服單相關的持久化 View。
    """

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        """
        Cog 載入時向 core.lifecycle 註冊定期清理函式，並註冊客服單相關的持久化 View。
        此時尚未連上 Discord 閘道，但 add_view() 不需要即時的 guild/channel 快取，
        且 TicketStore 的快取已在 bot.py 的 setup_hook() 載入完成，可以安全註冊。
        """
        from core import lifecycle
        lifecycle.register_cleanup_handler(self._cleanup_stale_tickets)
        self._register_persistent_views()

    def _register_persistent_views(self) -> None:
        """
        註冊客服單控制面板與既有開單面板的持久化 View，確保機器人重啟後按鈕仍可互動。
        """
        # 全域註冊 TicketControlView (關閉/刪除/紀錄按鈕)
        # 因為已經優化為無狀態 View，只需要註冊一次即可適用所有舊的客服單
        self.bot.add_view(TicketControlView())

        # 註冊 Ticket Panels (開單按鈕)，每個面板可能有不同的 reason，需要個別註冊
        ticket_data = TicketStore.data
        registered_count = 0

        for guild_id, guild_ticket_info in ticket_data.items():
            for panel in guild_ticket_info.get("panels", []):
                try:
                    view = TicketOpenButton(self.bot, panel.get("reason", "開單"), int(guild_id))
                    self.bot.add_view(view)
                    registered_count += 1
                except Exception as e:
                    logger.error(f"註冊 TicketPanel 失敗：{e}", exc_info=True)

        print(f"[資訊] 已註冊客服單控制面板，以及 {registered_count} 個開單面板的持久化視圖。")

    async def _cleanup_stale_tickets(self) -> None:
        """
        定期檢查並清除已失效的開單面板與客服單紀錄（例如頻道或訊息已被刪除）。
        """
        ticket_data = TicketStore.data
        ticket_changed = False

        for guild_id, guild_ticket_info in list(ticket_data.items()):
            guild = self.bot.get_guild(int(guild_id))
            if not guild:
                ticket_changed = await TicketStore.remove_guild(int(guild_id)) or ticket_changed
                continue

            # 清理開單面板 (Panels)
            for panel in guild_ticket_info.get("panels", [])[:]:
                channel = self.bot.get_channel(panel["channel_id"])
                if not channel:
                    panel_removed = await TicketStore.remove_panel(int(guild_id), panel["message_id"])
                    ticket_changed = panel_removed or ticket_changed
                    continue
                try:
                    await channel.fetch_message(panel["message_id"])
                except discord.NotFound:
                    panel_removed = await TicketStore.remove_panel(int(guild_id), panel["message_id"])
                    ticket_changed = panel_removed or ticket_changed
                except Exception as e:
                    logger.warning(f"檢查 Ticket Panel 訊息時發生錯誤，先保留：{e}")
                await asyncio.sleep(0.1)

            # 清理已開啟的客服單 (Tickets)
            # 只要檢查頻道還在不在即可，訊息不見沒關係 (反正 View 是全域的)
            for ticket in guild_ticket_info.get("tickets", [])[:]:
                channel = self.bot.get_channel(ticket["channel_id"])
                if not channel:
                    # 頻道已刪除，視為結案移除
                    ticket_removed = await TicketStore.remove_ticket(int(guild_id), ticket["channel_id"])
                    ticket_changed = ticket_removed or ticket_changed

        if ticket_changed:
            print("[背景任務] 已清理無效的 Ticket 紀錄。")

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        """
        當頻道被刪除時，若為客服單頻道則同步移除資料庫紀錄。

        Args:
            channel: 被刪除的頻道物件
        """
        if isinstance(channel, discord.TextChannel):
            await remove_ticket(channel.guild.id, channel.id)

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent) -> None:
        """
        當訊息被刪除時，若為客服單開單面板訊息則同步移除資料庫紀錄。

        Args:
            payload: 原始訊息刪除事件資料
        """
        if not payload.guild_id:
            return

        if await TicketStore.remove_panel(payload.guild_id, payload.message_id):
            print(f"[資訊] 偵測到 Ticket 面板訊息刪除，已清理紀錄（訊息 ID：{payload.message_id}）")


class TicketCommands(commands.Cog):
    """提供客服單面板建立指令。"""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.command(name="ticket", description=locale_str("ticket"))
    async def ticket(
        self,
        interaction: discord.Interaction,
        description: str,
        reason: str,
    ) -> None:
        """在目前頻道建立客服單入口面板。"""
        view = TicketOpenButton(self.bot, reason, interaction.guild.id)
        embed = discord.Embed(
            title=i18n.get_text("messages.ticket_embed_title", interaction.guild.id),
            description=description,
            color=discord.Color.blue(),
        )
        panel_created_message = i18n.get_text("messages.ticket_panel_created", interaction.guild.id)
        await interaction.response.send_message(panel_created_message, ephemeral=True)
        panel_message = await interaction.channel.send(embed=embed, view=view)
        await TicketStore.add_panel(
            interaction.guild.id,
            {
                "channel_id": interaction.channel.id,
                "message_id": panel_message.id,
                "reason": reason,
            },
        )
        log_message = i18n.get_text(
            "messages.ticket_created_log", interaction.guild.id, channel=interaction.channel.id
        )
        print(log_message)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(TicketSystem(bot))
    await bot.add_cog(TicketCommands(bot))

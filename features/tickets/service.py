from features.tickets import repository


class TicketRepositoryCache:
    """維護客服單與客服單面板的記憶體讀取快取。"""

    def __init__(self) -> None:
        self.data: dict[str, dict] = {}

    async def load_cache(self) -> None:
        """從資料庫重新載入全部客服單資料。"""
        self.data = await repository.get_all_data()

    def get_ticket_owner_id(self, guild_id: int, channel_id: int) -> int | None:
        """
        取得指定客服單頻道的擁有者 ID。

        Args:
            guild_id: 伺服器 ID
            channel_id: 客服單頻道 ID

        Returns:
            擁有者的使用者 ID；若找不到對應紀錄則回傳 None
        """
        data = self.data
        guild_id_str = str(guild_id)
        if guild_id_str in data:
            for ticket in data[guild_id_str].get("tickets", []):
                if ticket["channel_id"] == channel_id:
                    return ticket["user_id"]
        return None

    async def add_ticket(self, guild_id: int, ticket: dict) -> None:
        """新增客服單並更新快取。"""
        await repository.add_ticket(guild_id, ticket)
        guild_data = self.data.setdefault(str(guild_id), {"tickets": [], "panels": []})
        guild_data["tickets"].append(ticket)

    async def remove_ticket(self, guild_id: int, channel_id: int) -> bool:
        """移除客服單並更新快取。"""
        removed = await repository.remove_ticket(guild_id, channel_id)
        if removed:
            guild_data = self.data.get(str(guild_id), {})
            guild_data["tickets"] = [
                ticket for ticket in guild_data.get("tickets", []) if ticket.get("channel_id") != channel_id
            ]
        return removed

    async def add_panel(self, guild_id: int, panel: dict) -> None:
        """新增客服單面板並更新快取。"""
        await repository.add_panel(guild_id, panel)
        guild_data = self.data.setdefault(str(guild_id), {"tickets": [], "panels": []})
        guild_data["panels"].append(panel)

    async def remove_panel(self, guild_id: int, message_id: int) -> bool:
        """移除客服單面板並更新快取。"""
        removed = await repository.remove_panel(guild_id, message_id)
        if removed:
            guild_data = self.data.get(str(guild_id), {})
            guild_data["panels"] = [
                panel for panel in guild_data.get("panels", []) if panel.get("message_id") != message_id
            ]
        return removed

    async def remove_guild(self, guild_id: int) -> bool:
        """移除伺服器的全部客服單資料並更新快取。"""
        removed = await repository.remove_guild(guild_id)
        self.data.pop(str(guild_id), None)
        return removed


TicketStore = TicketRepositoryCache()

import uuid

from features.warnings import repository


class WarningCache:
    """維護定時提醒的記憶體讀取快取。"""

    def __init__(self) -> None:
        self.data: dict[str, dict] = {}

    async def load_cache(self) -> None:
        self.data = await repository.get_all_data()

    async def set_warning(self, warning_id: str, warning: dict) -> None:
        await repository.set_warning(warning_id, warning)
        self.data[warning_id] = warning

    async def save_draft(self, guild_id: int, draft: dict) -> None:
        warning_id = draft.get("id", f"warn_{uuid.uuid4().hex[:8]}")
        await self.set_warning(
            warning_id,
            {
                "guild_id": guild_id,
                "channel_id": draft.get("channel_id"),
                "role_id": draft.get("role_id"),
                "active": draft.get("active", True),
                "schedule": draft["schedule"],
                "content": draft["content"],
            },
        )

    async def remove_warning(self, warning_id: str) -> bool:
        removed = await repository.remove_warning(warning_id)
        self.data.pop(warning_id, None)
        return removed

    async def toggle_warning(self, warning_id: str) -> bool | None:
        new_active = await repository.toggle_warning(warning_id)
        if new_active is not None and warning_id in self.data:
            self.data[warning_id]["active"] = new_active
        return new_active


WarningStore = WarningCache()

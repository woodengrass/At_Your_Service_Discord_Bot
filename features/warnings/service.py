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

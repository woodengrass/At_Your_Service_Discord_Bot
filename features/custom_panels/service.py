from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from weakref import WeakValueDictionary

import discord

from features.custom_panels import repository


class CustomPanelCache:
    """維護自訂面板的記憶體讀取快取。"""

    def __init__(self) -> None:
        self.data: dict = {}

    async def load_cache(self) -> None:
        self.data = await repository.get_all_data()

    async def set_panel(self, message_id: int, panel_config: dict) -> None:
        await repository.set_panel(message_id, panel_config)
        self.data.setdefault("panels", {})[str(message_id)] = panel_config

    async def remove_panel(self, message_id: int) -> bool:
        removed = await repository.remove_panel(message_id)
        self.data.get("panels", {}).pop(str(message_id), None)
        return removed


CustomPanelStore = CustomPanelCache()


@dataclass
class PanelActions:
    click: Callable[[discord.Interaction, dict], Awaitable[None]]
    submit: Callable[[discord.Interaction, dict, str], Awaitable[None]]


panel_actions: WeakValueDictionary[discord.Client, PanelActions] = WeakValueDictionary()

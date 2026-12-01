from copy import deepcopy
from typing import TypedDict, TypeVar

from core import guild_settings_repository
from core.guild_setting_definitions import COMMON, SETTINGS, SETTINGS_BY_STORAGE_KEY, WHITELIST, Setting
from core.guild_settings_repository import StoredSettings

T = TypeVar("T")


class SettingsOverview(TypedDict):
    common: dict[str, object]
    modules: StoredSettings


class SettingsManager:
    """Read effective settings from the cache and persist changes before updating it."""

    def __init__(self) -> None:
        self._data: dict[int, StoredSettings] = {}

    async def load_cache(self) -> None:
        self._data = await guild_settings_repository.get_all_data()

    def guild_ids(self) -> tuple[int, ...]:
        return tuple(self._data)

    def get(self, guild_id: int, setting: Setting[T]) -> T:
        setting.require_registered()
        values = self._data.get(guild_id, {}).get(setting.section, {})
        return setting.resolve(values)

    async def set(self, guild_id: int, setting: Setting[T], value: T) -> None:
        await guild_settings_repository.set_value(guild_id, setting, value)
        self._cache_value(guild_id, setting, value)

    async def add_whitelist(self, guild_id: int, user_id: int) -> bool:
        ids = self.get(guild_id, WHITELIST)
        if user_id in ids:
            return False
        await self.set(guild_id, WHITELIST, (*ids, user_id))
        return True

    async def remove_whitelist(self, guild_id: int, user_id: int) -> bool:
        ids = self.get(guild_id, WHITELIST)
        if user_id not in ids:
            return False
        await self.set(guild_id, WHITELIST, tuple(member_id for member_id in ids if member_id != user_id))
        return True

    def _cache_value(self, guild_id: int, setting: Setting[T], value: T) -> None:
        if guild_id not in self._data:
            self._data[guild_id] = {COMMON: self._default_overview_common()}
        self._data[guild_id].setdefault(setting.section, {})[setting.key] = setting.encode(value)

    @staticmethod
    def _default_overview_common() -> dict[str, object]:
        return {setting.key: setting.default for setting in SETTINGS if setting.section == COMMON}

    def get_overview(self, guild_id: int) -> SettingsOverview:
        """Report recorded settings for display, including historical keys."""
        data = self._data.get(guild_id)
        if data is None:
            return {"common": self._default_overview_common(), "modules": {}}
        overview: StoredSettings = {}
        for section, values in data.items():
            overview[section] = {}
            for key, raw_value in values.items():
                setting = SETTINGS_BY_STORAGE_KEY.get((section, key))
                if setting is None:
                    overview[section][key] = deepcopy(raw_value)
                else:
                    overview[section][key] = setting.encode(setting.resolve({key: raw_value}))
        return {
            "common": overview.pop(COMMON, {}),
            "modules": overview,
        }


GuildSettings = SettingsManager()

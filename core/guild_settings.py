from collections.abc import Callable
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

    async def toggle(self, guild_id: int, setting: Setting[bool]) -> bool:
        value, _ = await self._update(guild_id, setting, lambda current: not current)
        return value

    def is_protection_exempt(self, guild_id: int, user_id: int) -> bool:
        """Check the guild's shared protection whitelist."""
        return user_id in self.get(guild_id, WHITELIST)

    async def add_whitelist(self, guild_id: int, user_id: int) -> bool:
        _, changed = await self._update(
            guild_id, WHITELIST, lambda ids: ids if user_id in ids else (*ids, user_id),
        )
        return changed

    async def remove_whitelist(self, guild_id: int, user_id: int) -> bool:
        def remove(ids: tuple[int, ...]) -> tuple[int, ...]:
            if user_id not in ids:
                return ids
            index = ids.index(user_id)
            return ids[:index] + ids[index + 1:]

        _, changed = await self._update(guild_id, WHITELIST, remove)
        return changed

    async def _update(self, guild_id: int, setting: Setting[T], update: Callable[[T], T]) -> tuple[T, bool]:
        value, changed = await guild_settings_repository.update_value(guild_id, setting, update)
        if changed:
            self._cache_value(guild_id, setting, value)
        return value, changed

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

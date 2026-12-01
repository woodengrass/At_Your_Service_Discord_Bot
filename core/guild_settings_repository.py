import json
from collections.abc import Callable
from typing import TypeVar

import aiosqlite

from core.database import database_operation
from core.guild_setting_definitions import Setting

T = TypeVar("T")
StoredSettings = dict[str, dict[str, object]]


async def get_all_data() -> dict[int, StoredSettings]:
    all_data: dict[int, StoredSettings] = {}
    async with database_operation() as db:
        async with db.execute("SELECT guild_id, section, key, value_json FROM guild_settings") as cursor:
            async for guild_id, section, key, value_json in cursor:
                guild_data = all_data.setdefault(guild_id, {})
                guild_data.setdefault(section, {})[key] = json.loads(value_json)
    return all_data


async def _write_value(db: aiosqlite.Connection, guild_id: int, setting: Setting[T], value: T) -> None:
    await db.execute(
        """
        INSERT INTO guild_settings (guild_id, section, key, value_json)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (guild_id, section, key) DO UPDATE SET
            value_json = excluded.value_json
        """,
        (guild_id, setting.section, setting.key, json.dumps(setting.encode(value), ensure_ascii=False)),
    )


async def set_value(guild_id: int, setting: Setting[T], value: T) -> None:
    setting.require_registered()
    async with database_operation(write=True) as db:
        await _write_value(db, guild_id, setting, value)


async def update_value(guild_id: int, setting: Setting[T], update: Callable[[T], T]) -> tuple[T, bool]:
    setting.require_registered()
    async with database_operation(write=True) as db:
        async with db.execute(
            "SELECT key, value_json FROM guild_settings WHERE guild_id = ? AND section = ? AND key IN (?, ?)",
            (guild_id, setting.section, setting.key, setting.legacy_key),
        ) as cursor:
            values = {key: json.loads(value_json) async for key, value_json in cursor}
        previous = setting.resolve(values)
        value = update(previous)
        changed = value != previous
        if changed:
            await _write_value(db, guild_id, setting, value)
    return value, changed

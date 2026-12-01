from weakref import WeakKeyDictionary

import discord

HoneypotHistory = dict[tuple[int, int], set[str]]

_histories: WeakKeyDictionary[discord.Client, HoneypotHistory] = WeakKeyDictionary()


def register_history(client: discord.Client, history: HoneypotHistory) -> None:
    _histories[client] = history


def unregister_history(client: discord.Client) -> None:
    _histories.pop(client, None)


def get_banned_texts(client: discord.Client, guild_id: int) -> list[str] | None:
    """Return the guild's recorded text, or None when the monitor is unloaded."""
    history = _histories.get(client)
    if history is None:
        return None
    all_texts = set()
    for (tracked_guild_id, _user_id), texts in history.items():
        if tracked_guild_id == guild_id:
            all_texts.update(texts)
    return list(all_texts)

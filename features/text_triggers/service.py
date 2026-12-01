import asyncio

from features.text_triggers import repository

TriggerResponse = str | list[str]
GuildMatches = tuple[dict[str, TriggerResponse], list[tuple[str, TriggerResponse]]]


class TextTriggerService:
    """Owns persisted trigger mutations and the listener's matching snapshot."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._matches: dict[int, GuildMatches] | None = None

    async def _get_matches(self) -> dict[int, GuildMatches]:
        async with self._lock:
            if self._matches is None:
                triggers = await repository.get_all_triggers()
                matches = {}
                for guild_id, guild_triggers in triggers.items():
                    exact = {}
                    wildcard = []
                    for word, config in guild_triggers.items():
                        if config["wildcard"]:
                            wildcard.append((word, config["response"]))
                        else:
                            exact[word] = config["response"]
                    matches[guild_id] = (exact, wildcard)
                self._matches = matches
                print("[資訊] 觸發詞快取已更新")
            return self._matches

    async def load(self) -> None:
        async with self._lock:
            self._matches = None
        await self._get_matches()

    async def get_response(self, guild_id: int, content: str) -> TriggerResponse | None:
        matches = await self._get_matches()
        guild_matches = matches.get(guild_id)
        if guild_matches is None:
            return None
        exact, wildcard = guild_matches
        return exact.get(content) or next((response for word, response in wildcard if word in content), None)

    async def get_guild_triggers(self, guild_id: int) -> dict[str, dict]:
        return await repository.get_guild_triggers(guild_id)

    async def add_trigger(self, guild_id: int, word: str, response: TriggerResponse, wildcard: bool) -> None:
        async with self._lock:
            self._matches = None
            await repository.add_trigger(guild_id, word, response, wildcard)

    async def delete_trigger(self, guild_id: int, word: str) -> bool:
        async with self._lock:
            self._matches = None
            return await repository.delete_trigger(guild_id, word)


text_triggers = TextTriggerService()

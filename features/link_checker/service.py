import asyncio

from features.link_checker import repository

ScamHashes = tuple[tuple[str, str], ...]


class LinkCheckerService:
    """Owns the keyword and image hash snapshots used by the console and listener."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._keywords: tuple[str, ...] | None = None
        self._scam_hashes: ScamHashes | None = None

    async def load(self) -> None:
        async with self._lock:
            self._keywords = None
            self._scam_hashes = None
            await repository.seed_default_keywords_if_empty()
        await self.get_keywords()
        await self.get_scam_hashes()

    async def get_keywords(self) -> tuple[str, ...]:
        async with self._lock:
            if self._keywords is None:
                self._keywords = tuple(await repository.get_all_keywords())
            return self._keywords

    async def get_scam_hashes(self) -> ScamHashes:
        async with self._lock:
            if self._scam_hashes is None:
                self._scam_hashes = tuple(await repository.get_all_scam_hashes())
            return self._scam_hashes

    async def add_keyword(self, keyword: str) -> bool:
        async with self._lock:
            self._keywords = None
            return await repository.add_keyword(keyword)

    async def remove_keyword(self, keyword: str) -> bool:
        async with self._lock:
            self._keywords = None
            return await repository.remove_keyword(keyword)

    async def add_scam_hash(self, phash: str, label: str) -> bool:
        async with self._lock:
            self._scam_hashes = None
            return await repository.add_scam_hash(phash, label)

    async def remove_scam_hash(self, phash: str) -> bool:
        async with self._lock:
            self._scam_hashes = None
            return await repository.remove_scam_hash(phash)


link_checker_data = LinkCheckerService()

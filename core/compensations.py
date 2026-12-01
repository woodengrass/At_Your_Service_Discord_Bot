import asyncio
import logging
from collections.abc import Awaitable, Callable
from functools import partial
from inspect import isawaitable


class Compensations:
    """Record how to undo changes made by one multi-step operation."""

    def __init__(self, logger: logging.Logger) -> None:
        self._logger = logger
        self._steps: list[tuple[str, Callable[[], Awaitable[object] | None]]] = []

    def defer(
        self, description: str, action: Callable[..., Awaitable[object] | None], /, *args, **kwargs
    ) -> None:
        self._steps.append((description, partial(action, *args, **kwargs)))

    async def rollback(self) -> int:
        """Undo in reverse order, logging each failure and returning the failure count."""
        failures = 0
        while self._steps:
            description, action = self._steps.pop()
            try:
                result = action()
                if isawaitable(result):
                    await result
            except (Exception, asyncio.CancelledError):
                failures += 1
                self._logger.exception("%s", description)
        return failures

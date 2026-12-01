from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Generic, TypeVar

from core.config import CONFIG

T = TypeVar("T")


@dataclass(frozen=True)
class Setting(Generic[T]):
    section: str
    key: str
    decode: Callable[[object], T]
    default: T
    use_global_default: bool = False
    legacy_key: str | None = None

    def resolve(self, values: Mapping[str, object]) -> T:
        if self.key in values:
            value = values[self.key]
        elif self.legacy_key is not None and self.legacy_key in values:
            value = values[self.legacy_key]
        elif self.use_global_default:
            value = CONFIG.get(self.section, {}).get(self.key, self.default)
        else:
            return self.default

        try:
            return self.decode(value)
        except ValueError:
            return self.default


ANTI_SPAM_MULTI_CHANNEL = Setting("anti_spam", "enable_multi_channel", bool, True, use_global_default=True)
ANTI_SPAM_SAME_CHANNEL = Setting("anti_spam", "enable_same_channel", bool, True, use_global_default=True)

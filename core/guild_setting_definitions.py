from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from core.config import CONFIG

T = TypeVar("T")
COMMON = "common"


def _identity(value: object) -> object:
    return value


@dataclass(frozen=True)
class Setting(Generic[T]):
    section: str
    key: str
    decode: Callable[[object], T]
    default: T
    use_global_default: bool = False
    legacy_key: str | None = None
    encode: Callable[[T], object] = _identity

    def require_registered(self) -> None:
        if self is not SETTINGS_BY_STORAGE_KEY.get((self.section, self.key)):
            raise ValueError(f"Use the registered guild setting for {self.section}.{self.key}")

    def resolve(self, values: Mapping[str, object]) -> T:
        if self.key in values:
            value = values[self.key]
        elif self.legacy_key is not None and self.legacy_key in values:
            value = values[self.legacy_key]
        else:
            return self.resolve_default()
        try:
            return self.decode(value)
        except ValueError:
            return self.resolve_default()

    def resolve_default(self) -> T:
        if self.use_global_default:
            config = CONFIG.get(self.section, {})
            if isinstance(config, dict) and self.key in config:
                try:
                    return self.decode(config[self.key])
                except ValueError:
                    pass
        return self.default


def _integer(value: object) -> int:
    if type(value) is int:
        return value
    if isinstance(value, str):
        return int(value)
    raise ValueError("Expected an integer or a decimal string")


def _optional_id(value: object) -> int | None:
    try:
        snowflake = _integer(value)
    except ValueError:
        return None
    return snowflake if snowflake > 0 else None


def _id_list(value: object) -> tuple[int, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(snowflake for item in value if (snowflake := _optional_id(item)) is not None)


def _text(value: object) -> str:
    if isinstance(value, str):
        return value
    raise ValueError("Expected a string")


def _optional_integer(value: object) -> int | None:
    return None if value is None else _integer(value)


def _encode_string_id(value: int | None) -> str | None:
    return None if value is None else str(value)


def _encode_string_ids(value: tuple[int, ...]) -> list[str]:
    return [str(snowflake) for snowflake in value]


# Switches retain legacy truthiness; snowflake encoders retain the original JSON shapes.
LOG_CHANNEL_ID = Setting(COMMON, "log_channel_id", _optional_id, None, encode=_encode_string_id)
WHITELIST = Setting(COMMON, "whitelist", _id_list, (), encode=_encode_string_ids)
LANGUAGE = Setting(COMMON, "language", _text, "zh-TW")

ANTI_RAID_ENABLED = Setting("anti_raid", "enabled", bool, False)
ANTI_SPAM_ENABLED = Setting("anti_spam", "enabled", bool, True)
ANTI_SPAM_MULTI_CHANNEL = Setting("anti_spam", "enable_multi_channel", bool, True, use_global_default=True)
ANTI_SPAM_SAME_CHANNEL = Setting("anti_spam", "enable_same_channel", bool, True, use_global_default=True)
ANTI_SPAM_ALLOWED_CHANNEL_IDS = Setting("anti_spam", "allowed_channel_ids", _id_list, (), encode=_encode_string_ids)
DELETE_LOG_ENABLED = Setting("delete_log", "enabled", bool, False)
HONEYPOT_CHANNEL_ID = Setting("honeypot", "channel_id", _optional_id, None, encode=_encode_string_id)
LINK_CHECKER_ENABLED = Setting("link_checker", "enabled", bool, False)
LINK_CHECKER_QR_CODE = Setting("link_checker", "qr_code_enabled", bool, True)
LINK_CHECKER_IMAGE_HASH = Setting("link_checker", "image_hash_enabled", bool, True)
PEOPLE_COUNTING_CHANNEL_ID = Setting("people_counting", "channel_id", _optional_id, None, encode=_encode_string_id)
PEOPLE_COUNTING_LAST_COUNT = Setting("people_counting", "last_count", _optional_integer, None)

VERIFICATION_ENABLED = Setting("verification", "enabled", bool, False)
VERIFICATION_RESTRICTED_ROLE_ID = Setting("verification", "restricted_role_id", _optional_id, None)
VERIFICATION_VERIFIED_ROLE_ID = Setting("verification", "verified_role_id", _optional_id, None)
VERIFICATION_REVIEW_ROLE_ID = Setting("verification", "review_role_id", _optional_id, None)
VERIFICATION_CHANNEL_ID = Setting("verification", "verify_channel_id", _optional_id, None)
VERIFICATION_NEW_ACCOUNT_DAYS = Setting("verification", "new_account_days", _integer, 7, use_global_default=True)
VERIFICATION_RISK_THRESHOLD = Setting("verification", "risk_threshold", _integer, 2, use_global_default=True)

WELCOME_CHANNEL_ID = Setting("welcome", "channel_id", _optional_id, None, encode=_encode_string_id)
WELCOME_TITLE = Setting("welcome", "title", _text, "")
WELCOME_DESCRIPTION = Setting("welcome", "desc", _text, "", legacy_key="message")
WELCOME_FOOTER = Setting("welcome", "footer", _text, "")
WELCOME_AVATAR = Setting("welcome", "avatar", bool, True)

SETTINGS = (
    LOG_CHANNEL_ID,
    WHITELIST,
    LANGUAGE,
    ANTI_RAID_ENABLED,
    ANTI_SPAM_ENABLED,
    ANTI_SPAM_MULTI_CHANNEL,
    ANTI_SPAM_SAME_CHANNEL,
    ANTI_SPAM_ALLOWED_CHANNEL_IDS,
    DELETE_LOG_ENABLED,
    HONEYPOT_CHANNEL_ID,
    LINK_CHECKER_ENABLED,
    LINK_CHECKER_QR_CODE,
    LINK_CHECKER_IMAGE_HASH,
    PEOPLE_COUNTING_CHANNEL_ID,
    PEOPLE_COUNTING_LAST_COUNT,
    VERIFICATION_ENABLED,
    VERIFICATION_RESTRICTED_ROLE_ID,
    VERIFICATION_VERIFIED_ROLE_ID,
    VERIFICATION_REVIEW_ROLE_ID,
    VERIFICATION_CHANNEL_ID,
    VERIFICATION_NEW_ACCOUNT_DAYS,
    VERIFICATION_RISK_THRESHOLD,
    WELCOME_CHANNEL_ID,
    WELCOME_TITLE,
    WELCOME_DESCRIPTION,
    WELCOME_FOOTER,
    WELCOME_AVATAR,
)

SETTINGS_BY_STORAGE_KEY: dict[tuple[str, str], Setting[Any]] = {
    (setting.section, key): setting
    for setting in SETTINGS
    for key in (setting.key, setting.legacy_key)
    if key is not None
}

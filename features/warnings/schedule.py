import re


def _parse_schedule_time(value: str) -> str | None:
    """
    驗證並正規化 24 小時制 HH:MM 時間。

    Args:
        value: 使用者輸入的時間

    Returns:
        合法時間字串；格式或範圍無效時回傳 None
    """
    normalized_value = value.strip()
    if re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", normalized_value) is None:
        return None
    return normalized_value


def _parse_schedule_days(value: str, frequency_type: str) -> list[int] | None:
    """
    解析每週或每月排程日期，並嚴格驗證格式與範圍。

    Args:
        value: 使用者輸入的逗號分隔日期
        frequency_type: weekly 或 monthly

    Returns:
        合法日期整數列表；格式或範圍無效時回傳 None
    """
    if frequency_type == "weekly":
        maximum_day = 7
    elif frequency_type == "monthly":
        maximum_day = 31
    else:
        return None
    day_tokens = value.split(",")
    if not day_tokens:
        return None

    normalized_tokens = [token.strip() for token in day_tokens]
    if any(re.fullmatch(r"[0-9]+", token) is None for token in normalized_tokens):
        return None

    days = [int(token) for token in normalized_tokens]
    if any(day < 1 or day > maximum_day for day in days):
        return None
    return days

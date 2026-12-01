import logging
import os
from collections.abc import Awaitable, Callable
from urllib.parse import urljoin, urlparse

import aiohttp

from features.link_checker.url_safety import is_safe_public_url

logger = logging.getLogger(__name__)

MAX_SHORT_URL_REDIRECTS = 3
REDIRECT_STATUS_CODES = {301, 302, 303, 307, 308}


async def unshorten_url(
    url: str,
    shortener_domains: set[str],
    request_redirect: Callable[[str], Awaitable[tuple[int, str | None]]],
) -> str:
    """
    若網址屬於已知短網址服務，還原為原始網址。

    Args:
        url: 原始網址

    Returns:
        還原後的網址；若非短網址或還原失敗則回傳原網址
    """
    parsed_url = urlparse(url)
    domain = parsed_url.hostname.lower() if parsed_url.hostname else ""
    if domain not in shortener_domains:
        return url

    current_url = url
    try:
        for _redirect_count in range(MAX_SHORT_URL_REDIRECTS + 1):
            if not is_safe_public_url(current_url):
                logger.warning("拒絕展開不安全的短網址目標：%s", current_url)
                return url

            status, location = await request_redirect(current_url)
            if status not in REDIRECT_STATUS_CODES or not location:
                return current_url
            current_url = urljoin(current_url, location)

        logger.warning("短網址重新導向次數超過上限：%s", url)
    except Exception as error:
        logger.error(f"短網址還原失敗：{error}", exc_info=True)
    return url


async def request_redirect(session: aiohttp.ClientSession | None, url: str) -> tuple[int, str | None]:
    """
    對單一 URL 發出不自動跟隨的輕量請求，回傳狀態碼與 Location。

    Args:
        url: 已通過基本結構驗證的網址

    Returns:
        HTTP 狀態碼與 Location 標頭；沒有 Location 時回傳 None
    """
    if session is None:
        raise RuntimeError("HTTP session 尚未初始化")
    async with session.head(url, allow_redirects=False) as response:
        if response.status not in {405, 501}:
            return response.status, response.headers.get("Location")

    headers = {"Range": "bytes=0-0"}
    async with session.get(url, headers=headers, allow_redirects=False) as response:
        return response.status, response.headers.get("Location")


async def check_google_safe_browsing(session: aiohttp.ClientSession | None, url: str) -> bool:
    """
    呼叫 Google Safe Browsing API 檢查網址是否為已知威脅。
    Google 已將 v4 的 threatMatches:find 方法標示為棄用，改用 v5alpha1 的 urls:search，
    此端點目前仍是 Google 標示的 Alpha 版本，格式未來仍可能調整。

    Args:
        url: 欲檢查的網址

    Returns:
        True 表示安全；若 API 未設定或呼叫失敗則預設回傳 True
    """
    api_key = os.getenv("GOOGLE_SAFE_BROWSING_KEY")
    if not api_key:
        return True

    api_url = "https://safebrowsing.googleapis.com/v5alpha1/urls:search"
    params = {"key": api_key, "urls[]": url}

    try:
        async with session.get(api_url, params=params, timeout=3) as response:
            if response.status == 200:
                data = await response.json()

                if data.get("threats"):
                    return False
            else:
                logger.error(f"Google Safe Browsing API 回應錯誤：{response.status}")
    except Exception as e:
        logger.error(f"Google Safe Browsing API 請求失敗：{e}", exc_info=True)

    return True

import logging

from pytest import LogCaptureFixture

from core.i18n import i18n
from hubs.server_setting.panel import format_config_embed


def test_format_config_embed_has_link_checker_setting_labels(caplog: LogCaptureFixture) -> None:
    """
    設定總覽顯示連結檢查設定時，不應因 enabled 等設定鍵缺翻譯而記錄錯誤。
    """
    data = {
        "common": {},
        "modules": {
            "link_checker": {
                "enabled": True,
                "qr_code_enabled": False,
                "image_hash_enabled": True,
            }
        },
    }

    with caplog.at_level(logging.ERROR, logger="core.i18n"):
        embed = format_config_embed(123, data)

    field, = embed.fields
    labels = i18n.translations["labels"]
    messages = i18n.translations["messages"]
    locale = i18n.get_lang(123)
    enabled, disabled = (messages[key][locale] for key in ("status_enabled", "status_disabled"))
    assert field.name == labels["link_checker"][locale]
    assert field.value.splitlines() == [
        f"└ {labels['enabled'][locale]}: {enabled}",
        f"└ {labels['qr_code_enabled'][locale]}: {disabled}",
        f"└ {labels['image_hash_enabled'][locale]}: {enabled}",
    ]
    assert not caplog.records

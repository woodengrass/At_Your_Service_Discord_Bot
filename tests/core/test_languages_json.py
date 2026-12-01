import ast
import json
import re
from pathlib import Path
from string import Formatter
from typing import Any

LANGUAGES_JSON_PATH = Path(__file__).resolve().parents[2] / "locales" / "languages.json"
EXPECTED_LANGUAGE_KEYS = frozenset({"zh-TW", "zh-CN", "en-US"})


def _raise_on_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """object_pairs_hook：同一物件內出現重複 key 時直接 fail，避免被靜默覆蓋掩蓋。

    Args:
        pairs: json 模組在解析一個物件時依序收集到的 (key, value) 列表。

    Returns:
        還原成一般 dict 供 json.load 正常使用。
    """
    seen: dict[str, Any] = {}
    for key, value in pairs:
        assert key not in seen, f"languages.json 出現重複 key，後者已靜默覆蓋前者：{key!r}"
        seen[key] = value
    return seen


def _load_languages_json() -> dict[str, Any]:
    """讀取 locales/languages.json 並在讀取過程中偵測重複 key。

    Returns:
        解析後的翻譯字典結構。
    """
    with LANGUAGES_JSON_PATH.open(encoding="utf-8") as file:
        return json.load(file, object_pairs_hook=_raise_on_duplicate_keys)


def test_catalog_has_unique_keys_and_complete_translations() -> None:
    catalog = _load_languages_json()
    assert catalog

    def check(node: dict[str, Any], path: str) -> None:
        assert isinstance(node, dict) and node, f"{path}: expected a nonempty object"
        if EXPECTED_LANGUAGE_KEYS.intersection(node):
            assert node.keys() == EXPECTED_LANGUAGE_KEYS, f"{path}: unexpected locales {sorted(node)}"
            for locale, text in node.items():
                assert isinstance(text, str) and text.strip(), f"{path}/{locale}: expected a nonblank string"
        else:
            for key, child in node.items():
                check(child, f"{path}/{key}")

    check(catalog, "catalog")


def _format_fields(template: str) -> set[str]:
    fields = set()
    for _, field, spec, _ in Formatter().parse(template):
        if field is not None:
            fields.add(re.split(r"[.\[]", field, maxsplit=1)[0])
            fields.update(_format_fields(spec))
    return fields


def test_literal_get_text_calls_supply_all_translation_fields() -> None:
    root = LANGUAGES_JSON_PATH.parents[1]
    sources = [root / "bot.py"]
    for package in ("admin", "core", "features", "hubs"):
        sources.extend(sorted((root / package).rglob("*.py")))

    translations = _load_languages_json()
    failures = []
    for source in sources:
        for call in ast.walk(ast.parse(source.read_text(encoding="utf-8-sig"))):
            if not isinstance(call, ast.Call):
                continue
            name = getattr(call.func, "attr", getattr(call.func, "id", None))
            if name != "get_text":
                continue
            keywords = {arg.arg: arg.value for arg in call.keywords}
            key = call.args[0] if call.args else keywords.get("key")
            if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
                continue

            location = f"{source.relative_to(root)}:{call.lineno} ({key.value})"
            templates = translations
            for part in key.value.split("."):
                templates = templates.get(part, {})
            if not templates:
                failures.append(f"{location}: unknown translation key")
                continue
            for language in sorted(EXPECTED_LANGUAGE_KEYS):
                missing = _format_fields(templates[language]) - keywords.keys()
                if missing:
                    failures.append(f"{location}: {language} missing {sorted(missing)}")

    assert not failures, "\n" + "\n".join(failures)

"""
合併前依序執行主專案與 discord_plugin_platform 各自的 pytest 和 Ruff。
即使其中一步失敗，仍會跑完四項檢查，再用 ASCII 輸出 PASS/FAIL 摘要；任一項失敗即回傳 1。

用法：python scripts/verify_before_merge.py
"""

import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_PLATFORM_ROOT = PROJECT_ROOT / "discord_plugin_platform"

VERIFICATION_STEPS: list[tuple[str, list[str], Path]] = [
    ("main-project pytest", [sys.executable, "-m", "pytest", "-q"], PROJECT_ROOT),
    (
        "main-project ruff",
        # 外掛平台有自己的 Ruff 設定，由下方的步驟單獨檢查。
        [sys.executable, "-m", "ruff", "check", ".", "--exclude", PLUGIN_PLATFORM_ROOT.name],
        PROJECT_ROOT,
    ),
    ("plugin-platform pytest", [sys.executable, "-m", "pytest", "-q"], PLUGIN_PLATFORM_ROOT),
    ("plugin-platform ruff", [sys.executable, "-m", "ruff", "check", "."], PLUGIN_PLATFORM_ROOT),
]


def run_step(step_name: str, command: list[str], working_directory: Path) -> bool:
    """
    執行單一驗證步驟並即時輸出結果。

    Args:
        step_name: 步驟顯示名稱
        command: 要執行的指令
        working_directory: 指令的工作目錄

    Returns:
        True 表示該步驟通過
    """
    print(f"\n=== {step_name} ({working_directory}) ===")
    completed_process = subprocess.run(command, cwd=working_directory)
    passed = completed_process.returncode == 0
    print(f"=== {step_name}: {'PASS' if passed else 'FAIL'} ===")
    return passed


def main() -> int:
    """
    跑完全部驗證步驟並總結。

    Returns:
        0 表示全部通過；1 表示至少一項失敗
    """
    results: list[tuple[str, bool]] = []
    for step_name, command, working_directory in VERIFICATION_STEPS:
        results.append((step_name, run_step(step_name, command, working_directory)))

    print("\n========== pre-merge verification summary ==========")
    for step_name, passed in results:
        print(f"  {'PASS' if passed else 'FAIL'}  {step_name}")
    all_passed = all(passed for _, passed in results)
    print("ALL GREEN - ready to ask the user to merge." if all_passed else "FAILED - do not merge until fixed.")
    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())

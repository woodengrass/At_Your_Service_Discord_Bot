"""
合併前依序執行主專案的 pytest 和 Ruff。
即使其中一步失敗，仍會跑完兩項檢查，再用 ASCII 輸出 PASS/FAIL 摘要；任一項失敗即回傳 1。

用法：python scripts/verify_before_merge.py
"""

import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
VERIFICATION_STEPS: list[tuple[str, list[str]]] = [
    ("main-project pytest", [sys.executable, "-m", "pytest", "-q"]),
    (
        "main-project ruff",
        [sys.executable, "-m", "ruff", "check", ".", "--exclude", "discord_plugin_platform"],
    ),
]


def run_step(step_name: str, command: list[str]) -> bool:
    """
    執行單一驗證步驟並即時輸出結果。

    Args:
        step_name: 步驟顯示名稱
        command: 要執行的指令

    Returns:
        True 表示該步驟通過
    """
    print(f"\n=== {step_name} ({PROJECT_ROOT}) ===", flush=True)
    completed_process = subprocess.run(command, cwd=PROJECT_ROOT)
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
    for step_name, command in VERIFICATION_STEPS:
        results.append((step_name, run_step(step_name, command)))

    print("\n========== pre-merge verification summary ==========")
    for step_name, passed in results:
        print(f"  {'PASS' if passed else 'FAIL'}  {step_name}")
    all_passed = all(passed for _, passed in results)
    print("ALL GREEN - ready to ask the user to merge." if all_passed else "FAILED - do not merge until fixed.")
    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())

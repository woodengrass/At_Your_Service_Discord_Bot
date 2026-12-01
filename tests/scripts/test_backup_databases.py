import datetime
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from scripts import backup_databases


def _create_sqlite_db(path: Path, value: str) -> None:
    """
    建立一個內含單一列資料的暫存 SQLite 資料庫，供測試驗證備份內容完整。

    Args:
        path: 要建立的資料庫檔案路徑
        value: 寫入資料表的內容，供之後斷言備份檔案是否保留了正確資料
    """
    connection = sqlite3.connect(str(path))
    connection.execute("CREATE TABLE marker (value TEXT)")
    connection.execute("INSERT INTO marker (value) VALUES (?)", (value,))
    connection.commit()
    connection.close()


def _read_marker_value(path: Path) -> str:
    """
    讀取備份檔案裡 marker 資料表的內容，用於驗證備份資料正確。
    """
    connection = sqlite3.connect(str(path))
    try:
        row = connection.execute("SELECT value FROM marker").fetchone()
    finally:
        connection.close()
    return row[0]


def test_backup_preserves_committed_rows_still_in_wal(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(backup_databases, "BACKUP_ROOT", tmp_path / "backups")
    source_path = tmp_path / "source.db"
    _create_sqlite_db(source_path, "before WAL")
    target = backup_databases.DatabaseTarget(name="test_db", source_path=source_path)
    backup_date = datetime.date(2026, 7, 13)

    with closing(sqlite3.connect(source_path)) as writer:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("UPDATE marker SET value = 'committed in WAL'")
        writer.commit()
        with closing(sqlite3.connect(f"{source_path.as_uri()}?immutable=1", uri=True)) as main_file_only:
            assert main_file_only.execute("SELECT value FROM marker").fetchone() == ("before WAL",)

        backup_path = backup_databases.backup_one_database(target, backup_date)

        assert backup_path == tmp_path / "backups" / "test_db" / "2026-07-13.db"
        assert _read_marker_value(backup_path) == "committed in WAL"


def test_rotate_old_backups_keeps_recent_and_monthly(tmp_path: Path, monkeypatch) -> None:
    """
    輪替應刪除超過保留天數的每日備份，但每月 1 號的備份不論多舊都保留。
    """
    monkeypatch.setattr(backup_databases, "BACKUP_ROOT", tmp_path / "backups")
    monkeypatch.setattr(backup_databases, "DAILY_RETENTION_DAYS", 7)
    target = backup_databases.DatabaseTarget(name="rotate_db", source_path=tmp_path / "unused.db")
    destination_directory = tmp_path / "backups" / target.name
    destination_directory.mkdir(parents=True)

    today = datetime.date(2026, 7, 13)
    recent_file = destination_directory / "2026-07-10.db"
    old_file = destination_directory / "2026-06-15.db"
    old_but_first_of_month_file = destination_directory / "2026-05-01.db"
    for file_path in (recent_file, old_file, old_but_first_of_month_file):
        file_path.write_text("placeholder")

    backup_databases.rotate_old_backups(target, today)

    assert recent_file.exists()
    assert not old_file.exists()
    assert old_but_first_of_month_file.exists()


@pytest.mark.parametrize(
    ("configured", "exit_code", "succeeded"),
    [(False, 0, True), (True, None, False), (True, 0, True), (True, 1, False)],
    ids=["unconfigured", "missing-executable", "copy-succeeds", "copy-fails"],
)
def test_rclone_copies_only_when_configured_and_reports_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, configured: bool, exit_code: int | None, succeeded: bool,
) -> None:
    backup_root = tmp_path / "local backups"
    remote = "gdrive:remote backups"
    arguments = tmp_path / "rclone-args.txt"
    monkeypatch.setattr(backup_databases, "BACKUP_ROOT", backup_root)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("RCLONE_ARGS_LOG", str(arguments))
    if configured:
        monkeypatch.setenv(backup_databases.RCLONE_REMOTE_ENV_VAR, remote)
    else:
        monkeypatch.delenv(backup_databases.RCLONE_REMOTE_ENV_VAR, raising=False)
    if exit_code is not None:
        if os.name == "nt":
            executable = tmp_path / "rclone.cmd"
            executable.write_text(
                '@echo off\n:next\n'
                f'if "%~1"=="" exit /b {exit_code}\n'
                '>> "%RCLONE_ARGS_LOG%" echo(%~1\nshift\ngoto next\n'
            )
        else:
            executable = tmp_path / "rclone"
            executable.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "$RCLONE_ARGS_LOG"\nexit {exit_code}\n')
            executable.chmod(0o755)

    assert backup_databases.sync_to_rclone_remote() is succeeded
    if configured and exit_code is not None:
        assert arguments.read_text().splitlines() == ["copy", str(backup_root), remote, "--checksum"]
    else:
        assert not arguments.exists()


def test_main_backs_up_and_rotates_without_rclone(tmp_path: Path, monkeypatch) -> None:
    """
    端到端：main() 應成功備份所有存在的資料庫、跳過不存在的資料庫，
    未設定 rclone 時整體視為成功。
    """
    monkeypatch.setattr(backup_databases, "BACKUP_ROOT", tmp_path / "backups")
    monkeypatch.setattr(backup_databases, "LOG_DIRECTORY", tmp_path / "logs")
    monkeypatch.setattr(backup_databases, "LOG_FILE", tmp_path / "logs" / "backup.log")
    monkeypatch.delenv(backup_databases.RCLONE_REMOTE_ENV_VAR, raising=False)

    existing_db_path = tmp_path / "existing.db"
    _create_sqlite_db(existing_db_path, "present")
    backup_directory = tmp_path / "backups" / "existing_db"
    backup_directory.mkdir(parents=True)
    expired = backup_directory / "2000-01-02.db"
    expired.touch()
    monkeypatch.setattr(
        backup_databases,
        "DATABASE_TARGETS",
        [
            backup_databases.DatabaseTarget(name="existing_db", source_path=existing_db_path),
            backup_databases.DatabaseTarget(name="missing_db", source_path=tmp_path / "missing.db"),
        ],
    )

    exit_code = backup_databases.main()

    assert exit_code == 0
    assert _read_marker_value(backup_directory / f"{datetime.date.today().isoformat()}.db") == "present"
    assert not expired.exists()
    assert not (tmp_path / "backups" / "missing_db").exists()


def test_main_reports_failure_when_backup_fails(tmp_path: Path, monkeypatch) -> None:
    """
    來源資料庫存在但備份過程失敗時（例如檔案損毀導致 sqlite3 拋例外），
    main() 應回傳非零結束碼，讓排程器能偵測到失敗。
    """
    monkeypatch.setattr(backup_databases, "BACKUP_ROOT", tmp_path / "backups")
    monkeypatch.setattr(backup_databases, "LOG_DIRECTORY", tmp_path / "logs")
    monkeypatch.setattr(backup_databases, "LOG_FILE", tmp_path / "logs" / "backup.log")
    monkeypatch.delenv(backup_databases.RCLONE_REMOTE_ENV_VAR, raising=False)

    corrupted_db_path = tmp_path / "corrupted.db"
    corrupted_db_path.write_text("not a real sqlite file")
    monkeypatch.setattr(
        backup_databases,
        "DATABASE_TARGETS",
        [backup_databases.DatabaseTarget(name="corrupted_db", source_path=corrupted_db_path)],
    )

    exit_code = backup_databases.main()

    assert exit_code == 1

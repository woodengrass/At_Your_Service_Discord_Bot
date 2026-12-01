# 已設定 rclone remote 卻上傳失敗時，備份腳本要以失敗結束

Date: 2026-12-02
Source: user

設定了 rclone remote，但找不到 rclone 執行檔或上傳失敗時，`backup_databases.py` 以非零狀態結束，不要改成只記警告、照樣回報成功。沒有設定 remote 時才只做本機備份。

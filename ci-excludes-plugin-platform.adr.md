# CI 只檢查主 bot，不包含 discord_plugin_platform

Date: 2026-12-02
Source: user

根目錄的 CI 與 `scripts/verify_before_merge.py` 只跑主 bot 的測試與 lint。discord_plugin_platform 目前無法安裝，維持現狀，不納入 CI。

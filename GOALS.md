# GOALS

## Goals
- 自架的多功能 Discord 管理 Bot：伺服器設定、防護（蜜罐、防洗版、防炸群、驗證、惡意連結與圖片詐騙偵測）、客服單、自訂面板、提醒、AI 摘要與語音轉文字。
- 介面支援繁體中文、簡體中文、英文。
- 程式碼結構要讓人能放心修改：單一職責、無重複邏輯、改一處不會壞多處。

## Non-goals
- （未定）

## Constraints
- Python 3.11、discord.py、SQLite（aiosqlite）。
- Windows 與 Linux 都要能執行。
- 未設定 Groq / Google Safe Browsing API Key 時，只停用對應功能，其他模組照常運作。
- 重構可改變使用者可見行為（指令、面板文字、流程、資料庫結構），但每項變更須先列出並經擁有者確認。

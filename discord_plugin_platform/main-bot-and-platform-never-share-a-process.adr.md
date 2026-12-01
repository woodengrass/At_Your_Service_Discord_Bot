# 主 bot 與外掛平台永遠不在同一行程內 import

Date: 2026-12-02
Source: agent
From: docs/adr/0001-track-l-rpc-transport-and-protocol.md（已移除）

## Need
外掛平台要能和主 bot 協作，但主 bot 是唯一持有 Discord Token、唯一的 Discord Application 身分。

## Tried
- 兩個專案都有頂層 `core/` 套件；2026-12 在兩個專案目錄各自執行 `find_spec("core")`，解析到不同套件。同一行程 import 兩邊會互相遮蔽。

## Decision
平台維持獨立 Python 服務（加上獨立的 Lua 子行程），只透過跨行程通訊和主 bot 協作；不要把平台當作主 bot 的 extension 直接 import。

## Revisit when
其中一邊的頂層 `core` 套件改名，或兩個專案合併成單一套件。

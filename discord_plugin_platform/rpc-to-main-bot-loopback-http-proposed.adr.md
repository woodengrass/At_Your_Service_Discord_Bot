# 主 bot ↔ 平台 RPC：提案為兩個本機 HTTP 服務（尚未確認、尚未實作）

Date: 2026-12-02
Source: agent
From: docs/adr/0001-track-l-rpc-transport-and-protocol.md（v2，狀態 Proposed，未經擁有者確認）

- 主 bot 以 `aiohttp.web` 只綁 `127.0.0.1` 提供能力查詢；平台另開一個 FastAPI app 接收事件分派，兩邊互為 client。
- 傳輸必須 Windows 與 Linux 都能跑；Unix domain socket 因 asyncio 在 Windows 不支援 `create_unix_server` 而被排除；gRPC 因依賴過重、仍要自行設計授權與 idempotency 而被排除。
- 平台查詢能力時必須帶主 bot 簽發的短效 execution lease（綁定 guild、plugin、允許的能力、呼叫次數上限），共用密鑰只用來證明「這是平台」。
- payload 只能是有 schema 的 primitive JSON（Pydantic `extra="forbid"`、`strict=True`），不得序列化 token、DB 連線或 Discord 物件；body 大小在 HTTP 層就限制。
- 完整的前版設計文件可從 git 歷史取回：`git show 5c9a980:docs/adr/0001-track-l-rpc-transport-and-protocol.md`。

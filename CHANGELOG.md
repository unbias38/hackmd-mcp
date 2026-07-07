# Changelog

格式依 [Keep a Changelog](https://keepachangelog.com/zh-TW/1.1.0/)。

## [0.2.0] - 2026-07-07

### Added

- **Trash 工具**：`hackmd_list_trash`、`hackmd_restore_note` — 刪除筆記後的後悔藥
- **update 支援 title / tags / description**（官方 2026-01-23 起支援，之前想改標題只能整篇換 content）
- **create 支援 tags / description / permalink**
- **list 類工具分頁**：`limit`（預設 20）+ `offset`，回傳 `{total, count, offset, has_more, next_offset, notes}`，並只保留 9 個關鍵欄位（原本整包 raw JSON 連上次編輯者的頭像網址都灌進 LLM context）
- **`hackmd_get_history` 支援 limit/offset**
- **Tool annotations**：全部 15 個工具標註 readOnly / destructive / idempotent hint（update/delete 標 destructive，MCP client 可做審批分級）
- 單元測試（pytest + respx，不打真 API）；CHANGELOG

### Changed

- **工具全部改名加 `hackmd_` 前綴**（`list_notes` → `hackmd_list_notes`）——公開散布的 MCP server 在把工具攤平在同一命名空間的 client 上，`get_me`/`delete_note` 這種泛用名衝突風險高。**Breaking change**：若你的 client 設定裡有舊工具名的 allowlist，需要更新
- 權限參數改用 `Literal` 型別（schema 層直接擋非法值，不用等 API 回 400）
- 錯誤訊息可行動化：401/403/404/429 各給具體指引；其他 4xx 截斷至 300 字元；接住連線失敗與 timeout
- create 只送出有提供的欄位；`comment_permission` 不再強制預設 `signed_in_users`（改用帳號預設）
- update 送空 payload 時直接擋下
- docstring 全面補「Returns」段與 title 優先序（content 內 YAML title / H1 會蓋掉 title 參數）、update 整篇覆蓋無版本保護的警告
- 啟動時若缺 `HACKMD_TOKEN` 在 stderr 印警告
- pyproject：版本改由 `__init__.py` 單一來源（hatch dynamic version）；`mcp>=1.8.0`

## [0.1.0] - 2026-06

初版：13 個工具（個人/團隊筆記 CRUD、profile、history、teams）。

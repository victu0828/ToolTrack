# Migrations

每次資料庫結構變更寫成一支編號的檔案，放在 `versions/`，依序執行。

規則：

- **已發布的 migration 不可修改**，要改就再加一支新的。
- MINOR 版本只做新增（加表、加欄位、加索引）。
- 刪除或改名欄位只能在 MAJOR 版本做，並附資料轉換。
- 只用標準型別 INTEGER / TEXT / REAL，避免 SQLite 專用語法。
- revision 用流水號（`0005`、`0006`…），`down_revision` 指向前一支。

目前的檔案：

| 檔案 | 內容 |
|---|---|
| 0001_core.py | 共用表：機台、分類樹、往來對象、對象類型、Pending 原因（含預設資料） |
| 0002_issues.py | Issue 模組：issues、issue_log |
| 0003_runs.py | Run 貨模組：runs、retests |
| 0004_sat.py | SAT 模組（0.1 版的表格）：sat_sessions、sat_items。0.2.0 起不再使用，保留到下一個 MAJOR 版本 |
| 0006_events.py | 事件模組：event_types、event_stages、events、event_log（含預設類型與 Move-in 的預設階段） |
| 0005_sat_tests.py | SAT 改版：sat_categories、sat_templates、sat_tests、sat_test_log，並把舊項目複製成測試紀錄 |
| 0007_actions.py | Actions 模組：action_categories、action_fields、actions、action_values |
| 0008_runs_updated_at.py | runs 多一欄 updated_at（最後更動時間），舊資料以結束或開始時間補上 |
| 0009_probe_cards.py | 探針卡模組：probe_card_fields、probe_cards、probe_card_values、probe_card_log |

# 決策：可選 theme，並允許 mod 改自己的兩個設定

日期：2026-12-24

狀態：Tom 於 2026-12-24 選定；實作版本 0.8.0。設計見 `docs/superpowers/specs/2026-12-24-attention-mod-themes-design.md`。

## 決策

- 新增兩個 theme：`預設`、`暖流`。深色與淺色背景各選一個，安裝或更新後都是 `預設`。
- 新 theme 可以用固定色碼。黃、綠、紅的意思不隨 theme 改變。
- 只在使用者按「套用」時，用 `$.config.set` 改 `attention-mod.darkTheme` 或 `attention-mod.lightTheme`。其他設定、權限模式都不碰。
- `$.config.list()` 只讀 `theme` 那一列，用來判斷背景深淺。
- 收起、關閉、頁碼存在 `$.state`（只在這個 session 內）。改設定會讓 Claude Code 重載 mod，不存的話面板會自己打開、跳回第一頁。
- 觀察資料（提示、工具結果、摘要）仍不寫入 `$.state`、store、檔案或 http。

## 後果

- 設定的選項文字就是存檔的值，發布後不能改名，否則已選的人會悄悄回到預設值。
- 改設定造成的重載會清掉 token 累計與回饋草稿。
- Quick Notes 有文字還沒存好時不能套用，因為重載會丟掉那些文字。

## 考慮過但未採用

| 方案 | 未採用原因 |
|---|---|
| 只有 `/config` 選單，不做套用按鈕 | 看預覽和改設定分在兩個地方，要來回切換 |
| theme 存在 `$.store`，不用設定 | `/config` 看不到，也不能用設定檔管理 |
| 單一 theme 設定，深淺自動換 | 不能深色用一個、淺色用另一個 |

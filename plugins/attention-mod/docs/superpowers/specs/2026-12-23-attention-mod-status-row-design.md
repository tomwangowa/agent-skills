# attention-mod 0.7.0：收起行與第二頁資訊

日期：2026-12-23

狀態：Tom 已確認設計；試驗通過；0.7.0 已實作。

> 2026-12-24 更新：「不由 mod 修改任何設定或模式」改為只在使用者按「套用」時改本 mod 的 `darkTheme` 或 `lightTheme`。見 [theme 設計](../specs/2026-12-24-attention-mod-themes-design.md)。

## 目標

這個 mod 會給別人使用，不能假設對方有自訂狀態列。

1. 收起時一行看得到 model、effort、branch、工作目錄、context 用量，各欄顏色不同。
2. 第二頁（`更多`）顯示工作目錄、branch、permissions mode 與設定方式、context 用量、token 用量。

## 收起行

0.7.1（2026-12-23）起目錄排在 branch 前面，是使用者實際看過 0.7.0 後的決定。

```
需要你：… | Opus 5.6 (high) | agent-skills | main | ctx 12% | /attention 打開面板
```

| 欄位 | 顏色 | 何時省略 |
|---|---|---|
| `需要你：…` | 黃色粗體 | 沒有在等使用者回覆 |
| model（0.9.2 起用 `breakdown.modelLabel` 的簡短名稱；沒有時，或名稱屬於切換前的模型時，用完整代號。第二頁維持完整代號。每五秒讀一次，換模型後最多晚五秒更新） | 青色 | 讀不到 |
| `(effort)` | 暗色 | model 沒有 effort |
| 目錄（只取資料夾名） | 終端預設色、粗體 | 讀不到 |
| branch | 洋紅 | 非 git、沒有 commit、讀取失敗、目錄剛換還沒重讀。分離 HEAD 顯示 `分離 HEAD` |
| `ctx N%` | 綠（<60）、黃（60–79）、紅（≥80） | 第一次回應前沒有數字 |
| `/attention 打開面板` | 暗色 | 窄終端機的收起畫面（旁邊已有「展開面板」） |

分隔線 ` | ` 用暗色。所有來自外部的文字（資料夾名、branch、model、等待內容）先去掉控制字元再組字串。

`statusline.js`（新的純函式模組）把狀態轉成 `[{key, text, tone}]`，狀態列、窄終端機收起畫面、純文字退路共用同一份。

### 畫在哪裡

- **dock 收起（parked）**：`ui.render` `StatusLine` hook，改寫 `props.text`，在原文後面接一行帶 SGR 色碼的文字。原文是 `null` 時只放這一行。沒有 parked 時原樣 `next(e)`。
- **純文字退路**：收起後兩個 tick 內 hook 沒有畫出這一行（非終端機、被管理設定擋掉、`maxRows` 小於原有行數加一），改用 `$.ui.status` 顯示同樣欄位的純文字。畫得出來就清掉它，兩者不同時出現。`/attention` 打開面板時兩邊都清掉。
- **窄終端機收起畫面**：面板內用有顏色的 `Text` 畫同一組欄位。

收起時立刻讀一次 session 數值，不等每五秒那一輪。

## 第二頁

| 欄位 | 內容 | 來源 |
|---|---|---|
| 工作目錄 | 完整路徑 | `$.session.cwd()` |
| branch | 主目錄與連結 worktree 都顯示；非 git 寫 `不是 git 資料夾`；沒有 commit 寫 `尚無 commit`。沿用現有的 `分離 HEAD`、`無法讀取`、`待下一回合更新`（0.9.4 起改為 `讀取中`） | 現有唯讀 git 指令 |
| permissions mode | 模式名稱（`default` 顯示為 `default（Manual）`），加一行 `Shift+Tab 切換` | `$.state.get({plugin:'engine', key:'mode'})`，每 tick 讀一次 |
| context | `12%（24k / 200k）` | `session.usage().context` 的 `tokens`，除以 `breakdown.rawMaxTokens`（0.9.1 起；原本用 `percent`、`window`，跟狀態列對不上） |
| token | 輸入、輸出、快取讀、快取寫的累計 | `turn.step` 結果的 `usage` |
| 花費 | 整個對話的估計美元 | `session.usage().cost.usd` |

原有的 model、effort、額度、skill、MCP 工具數、回饋表單不變。讀不到的值寫 `未知`。

「設定方式」按鈕展開三行：

- 對話中：`Shift+Tab` 循環切換。`dontAsk` 不在循環裡；`bypassPermissions` 要啟動時已啟用才在。
- 預設值：`~/.claude/settings.json` 的 `permissions.defaultMode`。`auto`、`bypassPermissions` 寫在專案設定檔不會生效。
- 啟動時：`claude --permission-mode <模式>`。

目前可展開的區塊只有子代理，按鈕的 key 和文字寫死在 `drawDock`。改成每個區塊自帶按鈕，`drawDock` 與 `drawInlineSections` 都支援。

## 資料規則

- **累計 token**：主工作與子代理都算；`usage` 是 `null` 就跳過。session-reset 時歸零。回應回來時 `sessionId` 已經不同就丟掉（不能比 `epoch`，它每次新提問都加一）；開始時新 id 還沒綁定的例外，算進後來綁定的對話。標示 `面板載入、/clear 或 /resume 起累計`。
- **花費**另外含面板自己做摘要的費用，跟 token 累計不會完全對得上，寫進 README。
- **branch**：除了 `turn.start`，主工作的 `turn.complete` 也讀一次。
- **git 結束代碼 128**：stdout 第一行是絕對路徑代表有 repo 但沒有 commit，否則才是非 git。沒有 commit 的情況 `commonDir` 維持 `null`，Quick Notes 的儲存 key 不變。
- 所有讀取維持唯讀，失敗包在 `try/catch`，不影響呼叫端。

## 相容性與連帶修改

- 版本 0.7.0：`plugin.json` 與 `meta.js`。
- 目標版本改為 2.1.357。新介面只在這版確認過，更舊的版本可能整個模組載不進來。
- `.claude/CLAUDE.md` 的被動觀察允許清單加上 `$.state.get`（engine `mode`）與 `StatusLine` render；`docs/runtime-api.md`、README 同步更新。

## 測試

- `statusline.js`：欄位順序、各種省略情況、顏色門檻、控制字元清除。
- `worktree.js`：主目錄顯示、非 git、沒有 commit。測試預設的 git 回應是 128，部分舊測試會照預期改寫。
- StatusLine hook：parked 與否、原文為 `null`、`maxRows` 不足時走退路、兩者不同時出現。
- 第二頁：各欄位、`未知`、展開與收起、token 累加與歸零。

## 試驗結果（2026-12-23，Claude Code 2.1.357，macOS）

用暫存目錄的試驗 mod 以 `--plugin-dir` 載入（載入層級 `user`，`cc-plugin-sec-default` 放行），在虛擬終端機裡跑，沒有送出提問。

已驗證：

- `claude -p` 下，`plan`、`acceptEdits`、`bypassPermissions` 都讀到正確的模式。
- 互動 session 按 `Shift+Tab`，讀到 `plan` → `auto` → `default`。
- 有自訂狀態列時，新行接在後面，原本的青、黃、綠色碼仍在；沒載入使用者設定時，新行也畫得出來。`maxRows` 是 5。

未驗證：

- 在真實終端機裡的實際觀感、窄視窗的截斷。
- 從 marketplace 安裝的版本（發版後再驗）。
- Team／Enterprise 管理設定下的行為。

## 不做

- 不由 mod 修改任何設定或模式。
- 不動第一頁與 Quick Notes。
- 桌面版等其他介面不上色。

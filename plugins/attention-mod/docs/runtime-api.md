# 本機 API 契約

取得方式：以最小空 Mod 啟動 `claude --plugin-dir .`，未提交模型提示。
本機產生檔：`.claude-plugin/types/claude-code/index.d.ts`，第一行標示 2.1.288。`agent.list`、`process.run`、`session.cwd` 依 2.1.310 的型別檔整理（見下）；`$.store`、`$.session.model()`、`$.session.usage()`、`turn.step` 依 2.1.312 的型別檔整理。2.1.288 未確認有這些項目。0.7.0 起目標版本是 2.1.357，`$.state.get` 的 `mode` 與 `StatusLine` render 依 2.1.357 的型別檔與實測整理。

- `model.complete(request, { signal? })`：回傳 `ModelCompleteResult`；成功有 `isAnswered/text/usage`，失敗有 `isAnswered: false/reason/usage`。可設定 `maxTokens/timeoutMs`；拒絕送出的請求可能 reject。
  - `maxTokens` 上限是模型的輸出上限與 64000 取較小者，超過會被拒絕（型別檔）。官方文件的模型總覽（2026-12-31 查）列出 Haiku 5.5 是 128K、Haiku 4.5 是 64K，所以筆記匯出最多要求 64000。結果沒有 stop reason，是否被截斷要用 `usage.output_tokens` 判斷。
  - Haiku 5.5 沒有指定 `thinking` 時會思考，思考算在 `maxTokens` 與 `usage.output_tokens` 裡（官方 Thinking configuration，2026-12-31 查）。`thinking:false` 不會寫進送出的請求，`effort` 會；送出的 `max_tokens` 比要求的多 2048（2.1.358，用本機假 API 看到的）。
  - 請求物件用變數傳入時，`claude plugin validate` 的呼叫清單會多列 `$.model.fork`（它無法排除 `from`），所以欄位要直接寫在呼叫處。
- `session.messages()`：主對話的 `role/text/toolUses/toolResults?`，沒有穩定 row id；初次重建產生本地來源識別。即時 `session.append` 有 `uuid/door/origin/agentId?/message.content`，可識別追加列與子代理。
- `tool.call`：工具參數在事件頂層，帶 `tool_use_id` 與可選 `agentId`；結果有 `deny` 或 `result/text?/isError?`。拒絕與一般工具失敗須分開；無結構化取消訊號時，不能從錯誤文字自信判定取消。
- `session.end`：帶 reason、sessionId、resume。`clear/resume` 後程序仍存活；不能假設 `session.start` 再次執行。0.4.7 起不用 `classic.SessionStart`：有 managed settings 的機器上，內建 `cc-plugin-sec-default` 會讓 `classic.*` 繞過使用者裝的 plugin（2.1.304 起實際看到）。改以 `$.session.id()` 是否變動判斷新對話：`session.end` 之後等 id 換掉；沒有 `session.end` 而 id 換了（fork）就重設。
- `$.session.cwd()`：回傳目前工作目錄的字串（型別 `string`）。
- `$.process.run(argv, init?)`：回傳 `{ exitCode, stdout, stderr }`；`init` 可帶 `cwd`、`env`、`stdin`、`timeoutMs`。本外掛只跑一個唯讀指令 `git --no-optional-locks rev-parse --path-format=absolute --git-dir --git-common-dir --abbrev-ref HEAD`，`timeoutMs` 為 2000。目錄輸出若不是絕對路徑，面板顯示「無法讀取」，不猜測。
- `$.agent.list()`：回傳 `AgentInfo[]`，欄位有 `id`、`type`、`description`、`status`；沒有時間欄位。`status` 為 pending、running、waiting、idle、completed、failed、killed 其中之一。
- `$.store`：Quick Notes 用的 `get`、`set`、`delete`、`keys`。key 是 `notes:<git 共用目錄>`；不在 git 裡時是 `notes-cwd:<目錄>`。值是字串；`get` 沒有資料時回傳 undefined（視為空筆記），非字串視為讀取失敗、不覆寫。整個 store 上限 4 MiB。
  - 兩邊都改過、還沒選的文字放在 `notes-draft:<筆記的 key>#<隨機 id>`，值也是字串。路徑可能含 `#`，所以用最後一個 `#` 分開。
  - `get(key, { isVersioned: true })` 回 `{ value, version }`，沒有值時 `version` 是 0。版本號不會遞增，只能比較是否相同；沒帶 `ifVersion` 的寫入也會改變它（2026-12-31 在 2.1.358 用兩個真實 session 測過）。型別檔另外寫到，沒有寫入時它也可能改變，所以條件不符但文字沒變時會再試。
  - `set`／`delete` 帶 `{ ifVersion }`：不符時不丟錯、不寫入，回 `{ isSet: false, version }`／`{ isDeleted: false, version }`（同上，實測過）。
  - 沒有變更通知，另一個 session 的寫入要自己再讀一次才會知道。
- `$.session.model()`：回傳目前模型字串。讀取失敗時保留上次的值，不清空。
- `$.state.get({ plugin: 'engine', key: 'mode' })`：`.value` 是目前的權限模式字串。每個 tick 讀一次，失敗顯示「未知」。
- `$.state.get`／`$.state.set({ plugin: 'attention-mod', key: 'ui' })`：收起、關閉、頁碼，型別在 `types/index.d.ts`。改設定造成的重載後還在；`/clear` 會清空（2.1.358 實測），所以綁到新 session 後要再存一次；全新的 session 是 `undefined`；`--resume` 後是否還在沒有驗證。
- `$.config.list()`：回傳 `/config` 的每一列。本外掛只讀 `key` 為 `theme` 的 `value`（例如 `dark-ansi`、`light`），啟動時與每五個 tick 各讀一次，失敗保留上次的值。同時只有一個讀取在進行，其他呼叫共用它的結果；啟動時最多等 2 秒，其他時候不等。
- `$.config.set({ key, value })`：成功回 `{ value }`，被拒絕回 `{ deny }`。自己的設定 key 是 `attention-mod.<欄位>`。成功時 mod 會先重載，`set` 之後的程式不會執行到；重載會再觸發 `session.start`、模組變數重設、不觸發 `ui.close`。
- `ui.render` 的 `StatusLine`：props 有 `text`（`null` 表示沒有輸出，只有這裡可含 SGR 色碼）、`isManaged`、`isWorking`、`maxRows`、`columns`；只有終端機有。本外掛只在 parked 時於原文後接一行。`$.ui.status` 只收純文字，不能上色。
- `$.session.usage()` 另回傳 `context.{percent,tokens,window}` 與 `cost.{usd,hasUnknownPrice?}`。`turn.step` 的結果帶 `usage`（`input_tokens`、`output_tokens`、`cache_read_input_tokens`、`cache_creation_input_tokens`），可能是 `null`。`context.percent` 是 `tokens` 除以模型完整視窗，跟狀態列指令收到的 `context_window.used_percentage` 不同：後者除以自動壓縮視窗，也就是 `context.breakdown.rawMaxTokens`（2.1.352 與 2.1.358 實測；型別檔寫兩者相同，與實測不符），超過時停在 100（只在 2.1.358 測過）。本外掛用 `contextFill` 換算成後者。`breakdown.percentage` 也不能直接用：回合中途它會加上估計值，第一次回應前也有數字，狀態列都沒有。
- `$.session.usage({ breakdown: 'summary' })`：回傳 `rateLimits`（`kind` 是 `five_hour`、`seven_day` 或 `spend_limit`，`percentUsed` 是已用百分比）與 `context.breakdown`。本外掛讀 `breakdown.model` 與 `breakdown.modelLabel`（簡短名稱，與狀態列的 `model.display_name` 相同，2.1.358 的 Opus 5.6、Haiku 5.5 與 2.1.352 的 Opus 5.5 實測；Claude Code 不認得的模型沒有這個欄位）、`breakdown.skills`（`includedSkills`／`totalSkills`）與 `breakdown.mcpTools`；`mcpTools` 每個工具一筆，所以計數是工具數，不是伺服器數。每五個計時 tick 讀一次，失敗保留上次讀數。
- `turn.step`：`async function*` 的 hook，先 `yield* next(e)` 原樣傳遞。主迴圈的步驟把 `e.effort ?? null` 記入 `session.effort`；帶 `agentId` 的子代理步驟不改動主 effort，但 token 照樣累計。實機的 effort 值尚未驗證（第 9 項）。
- 測試 kit：host 對 `$` 的回答要包成 `{ value }`，`process.run` 也一樣；裸物件會讓 hook 被跳過（`returned neither { value } nor { deny }`）。`tests/fixtures.ts` 的 `host()` 已包好。
- `$` 呼叫本身沒有等待上限，等待時間也不算進 hook 的執行額度，`$.clock` 的等待例外（型別檔寫的，未實測），要有期限得自己計時。
- `clock.after/every` 回傳有 cancel 方法的計時器；`after` 只用在啟動的 2 秒期限；模型呼叫僅從背景 callback 開始。
- `Input` 在終端機按 Enter 後會自己清空，不觸發 `change`；清空後再按 Enter 會送出空字串。畫同樣的 `value` 不會補回，緊接著的兩次繪製可能只畫後一次（2.1.358 實測）。`ui.key` 不呼叫 `next` 就能先收下按鍵，但一次讀進多個按鍵、貼上，或 50 毫秒內沒回答時不適用（型別檔）。
- `ui.open` 回傳 isPlaced 與可選 reason，不保證自動面板已放置；不傳 focus: true。`ui.render` Pane 的 requestId 對應面板 id。
- `ui.render` AskUserQuestion 確認問題已呈現；`tool.call` 結束時解除對應等待。權限路由 ask 不能直接視為人工等待，只標「等待狀態不明」。0.4.7 起不再聽 `classic.Notification`（理由同上），所以不會再標成「有權限通知」。

VERIFIED：版本、上述宣告及最小 Mod 成功載入；觀察器測試已確認缺少 hook 時失敗。
真實背景摘要、窄終端機面板、clear 與啟動時 resume 已實測；詳細範圍見 [原型結果](prototype-results.md)。NOT VERIFIED：完整人工授權流程、執行中 /resume、Desktop 實際繪製。原生驗證／測試不等同 tsc 編譯。

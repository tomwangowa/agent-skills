# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 這是什麼

`attention-mod`：Claude Code Mod（function hooks plugin）的本機原型。在目前工作階段旁開一個面板「你到底在忙什麼」，顯示目標、Claude 的工作脈絡、正在執行的工具、最近證據與待回答訊號。目標版本是 Claude Code 2.1.357。

改 `hooks/` 之前先載入 `plugin-authoring` skill，Mod 的 hook 介面、熱重載和除錯方式在那裡。

## 指令

```sh
claude plugin validate --strict .   # npm run validate；含 calls inventory
claude plugin test .                # npm test；跑 tests/ 下所有 *.test.ts
claude --plugin-dir "$PWD"          # 實際載入 Mod 試用，面板沒出現就輸入 /attention
.claude/skills/verify-attention-mod/scripts/verify.py run   # 操作真實的 claude 並讀回畫面，約一分鐘，不花額度
```

- 改了 `hooks/` 就要跑 `verify-attention-mod` skill 並看它留下的畫面，再說完成或 commit。測試 kit 跟真實終端機不同，按 Enter 會清空輸入框就是測試沒發現的。`verify.py real-haiku` 會花錢，每次都要先問 Tom。
- `claude plugin test` 只吃資料夾參數，沒有單檔或單一測試的篩選選項。
- 本機沒有 `tsc`，型別只在編輯器裡檢查；validate／test 通過不代表型別編譯通過。
- `.claude-plugin/types/` 是 Claude Code 啟動 `--plugin-dir` 時在本機產生的型別（已 gitignore）。API 形狀以這份為準，公開 GitHub 上的型別檔版本較舊，跟本機不同。

## 架構

`hooks/hooks.json` 只載入 `hooks/register.js`。它持有所有可變狀態並接上事件；其他模組都是純函式，方便單獨測試：

- `state.js`：`reduceState(state, event)`，immutable reducer。處理 source、tool-start/end、wait、turn、new-prompt、session-reset、external-input；外部輸入放在 `inputs`／`inputsSince`，跟 `sources` 分開。`session-reset` 換到新 session 時，只保留目前 epoch、而且 sessionId 是 `UNKNOWN_SESSION`／`BETWEEN_SESSIONS` 或已是新 id 的列（`reconnect()` 可能先換 id 再 reset）。`boundedText` 以 Unicode code point 截斷並插入 `[truncated]` 標記。
- `snapshot.js`：從 sources 挑出目標來源、goal context、近期 user 提示，再補其他新素材，序列化後整份 prompt 不超過 8,000 code points（JSON escaping 也算在內）。
- `summary.js`：固定的 system prompt，加上 `parseSummary` 嚴格驗證。只接受 `goal/context/evidence` 三個 key，每欄 null 或 `{text, sources}`，text 最多 160 code points，引用的來源必須存在於快照。`context` 只能引用 `assistant`，`evidence` 只能引用 `tool`／`tool-success`／`tool-error`／`tool-denied`／`tool-cancelled`。`unwrapSummaryJson` 只拆掉完整、單一的 ```` ```json ```` 外框。
- `scheduler.js`：同一份 `sessionId:epoch:revision` 只試一次（失敗不重試），開始時間相隔至少 60 秒，同時最多一個呼叫。
- `view.js`：`paneRows` 把狀態轉成區塊（摘要、即時、外部輸入；有工作樹或子代理的讀取結果時，再加「工作樹」「子代理」；第二頁另有「模型」「權限」「用量」「額度與載入」，可展開的區塊自帶 `toggle`），只帶語意色調不帶顏色，框線色調跟文字不同時另給 `frame`（第二頁只有框線用主色，因為主色的字在 dock 的灰底上不好讀）；`liveTone` 決定即時區塊色調、`actionDot` 決定「動作」的點（「需要你」的點在 `paneRows` 裡依有無等待決定）；`inlineFields`／`footerNotes` 還原 0.2.0 的平面順序；`paneLines` 是純文字版本。不呼叫模型。`sectionById(view, id)` 讓兩種版面都依 id 取區塊，不依位置。
- `theme.js`：純函式，theme 資料與設定解析。`colorFor(tone)` 是 `預設` 的具名色，未知色調回傳 undefined；`toneColor(theme, tone)` 先查 theme 再退回 `colorFor`。`settingsFrom` 把無效設定換成預設值；`resolveBackground` 判斷深淺，`dock` 只看 Claude Code 主題（host 畫 dock 底色），收起行與 inline 用終端機背景。目前的 theme 由 `themeFor(placement)` 算出後當參數傳給繪圖函式，不放全域變數，因為 Theme 頁會同時畫多個。theme 名稱與設定選項就是存檔的值，發布後不能改名；`SETTINGS` 要和 `plugin.json` 的 `userConfig` 一起改。分隔符號選「圖示」時 `icons` 為 true，圖示依欄位定在 `statusline.js` 的 `FIELD_ICONS`（Nerd Font 字碼，寫成 `\u` 跳脫），沒有圖示的欄位（提示）退回 theme 自己的分隔符號；mod 讀不到終端機字型，所以不能設成預設值。色塊 theme 由 `blockTheme` 產生，新增一個要同時改 `THEMES`、`plugin.json` 的兩份選項與 README 的出處；`theme.test.ts` 會檢查每個色塊的文字對比至少 4.5。`register.js` 依 `e.props.placement` 呼叫 `drawDock`（圓角框）或 `drawInline`（平面）。標題列由 `drawHeader` 畫（標題、一格空白、「收起面板／展開面板」toggle）。toggle 依 `e.props.placement` 分兩種：inline 切換 `collapsed`（不隨 session-reset 重設，重載後由 `ui-state.js` 還原），收起時只畫標題列與 `drawFoldedRow`（`statusline.js` 的欄位，不含提示）；dock 的高度由 host 決定、縮不了，所以 toggle 呼叫 `park()`：設 `parked`、`$.ui.close`，之後由 `ui.render` `StatusLine` hook 把收起行接在使用者狀態列後面。hook 兩個 tick 內沒畫到時，`syncParkedStatus` 改用 `$.ui.status` 釘純文字，畫得出來就清掉，兩者不同時出現；`/attention` 兩邊都清。`collapsedLine(view)` 現在只用來取「需要你」的文字。dock 一律畫完整版面、不理會 `collapsed`。測試 kit 的 `$` 沒有 `$.ui.close`，所以原生 × 只有直接呼叫 hook 的測試（`registration.test.ts` 與 `native-close.test.ts`），host 真的會觸發要實機確認（`park()` 走的是外掛自己的 `$.ui.close`，有測）。
- `worktree.js`：純函式。`parseWorktree` 讀 `git rev-parse` 的前三行（git dir、common dir、branch），判斷連結工作樹、主 checkout 或分離 HEAD；`worktreeView` 決定工作目錄區塊顯示什麼（任何目錄都顯示，非 git、沒有 commit 各有文字），目錄跟讀取時不同就顯示「讀取中」，不沿用舊分支（0.9.3 起計時器一發現換目錄就由 `readKey` 重讀，所以只會短暫出現）；`rowBranch` 給收起行，只回傳在目前目錄讀到的分支名。
- `ui-state.js`：純函式，驗證從 `$.state` 讀回的 `parked`／`closed`／`collapsed`／`page`。改設定會重載 mod，所以使用者改變這四個值時都要呼叫 `viewChanged($)`（把 `viewFrom` 設成 `person`，再 `saveUi($)`）；`/clear` 會清空 `$.state`，`rebind()` 綁到新 session 後要直接用 `saveUi($)` 再存一次，不能標記。`startupView` 決定啟動時讀到的結果變成什麼畫面。`session.start` 同時讀畫面狀態與 Claude Code 主題，共用 2 秒期限（`$` 呼叫本身沒有等待上限）：畫面狀態一讀到就由 `landView` 套用，不等主題，否則使用者這時的操作會從初始值算起；只有開面板（`openAtStart`）要等主題。主題逾時就先用深色開面板；畫面狀態逾時就不開，晚到再開。`viewFrom` 是 `person` 時，讀到的狀態丟掉，也不自動開面板。`viewFrom` 是 null（未知）時 `saveUi` 把 `closed` 存成 true，避免下次重載自己打開。
- `preview.js`：純函式，第三頁（Theme）的內容，第一行是背景與使用中的 theme。Quick Notes 在第四頁，分頁標籤是 `Notes`。
- `notes.js`：純函式，Quick Notes 的狀態轉換。多個 session 共用一份筆記，所以每次寫入都帶著它要取代的版本（`ifVersion`）。`base` 是畫面文字的出發點，文字跟它不同就是還沒存；`theirs` 有值代表兩邊都改了（這時 `text` 是自己的）；`draft` 是還沒選之前，自己那份存在 store 的位置；`waiting` 是其他 session 留下、還沒選的，畫面上的文字若是這種而且沒人在這裡打過字，`borrowed` 為 true。輸入一律走 `editSeen`，帶著畫出那個輸入框時的 `notes`：事件可能在文字被換掉之後才送到。真實終端機的輸入框按 Enter 會自己清空，下一個字就會取代整份筆記，所以 `register.js` 用 `ui.key` 先收下筆記欄位的 Enter（`takeEnter`，靠 `focused` 判斷鍵盤在不在那裡）；沒攔到的情況才走 `emptied` 與 `afterEnter`。改這一段一定要跑 `verify.py run enter repeat`，測試 kit 驗不到。`nextStep` 決定下一步，`draft` 一定要等選好的內容寫進主筆記後才刪。版本號只能比較是否相同，不能比大小。
- `register.js` 的筆記存取一律經過 `inTurn`，一次一件，否則較早開始的讀取會在存檔後才回來，把舊文字放回畫面。打字和按鈕直接改 `notes`，不排隊，所以每次 `await` 之後都要從當下的 `notes` 合併。每個 store 呼叫都要包 `inTime`，否則一次沒回應就擋住之後所有存檔。離開筆記（換目錄、結束 session、套用 theme）用 `putAway`：它會重寫一次 `draft`，因為別的 session 可能已經處理掉。只有第四頁顯示在畫面上時才每秒讀一次。
- `markdown.js`：純函式。`layoutRequest` 是送給 haiku 的排版請求，`acceptedLayout` 決定能不能用它的回覆，規則是 Tom 訂的（見 `docs/decisions/2026-12-31-quick-notes-sync.md`），要放寬先問他。Haiku 5.5 一定會思考，也算在 `maxTokens` 裡，所以上限要多留。逐行比對不要改回單一正規表示式找成對的星號：很長的一行會跑好幾秒，面板會卡住。
- `register.js` 的 `applyTheme`：先存畫面與筆記再 `$.config.set`，因為成功時 mod 會先重載，之後的程式不會執行到。
- `statusline.js`：純函式。`statusSegments` 把狀態轉成欄位，`styleRow` 加上 theme 變成逐段樣式，狀態列、窄視窗與預覽都用它；`segmentsAnsi`／`segmentsText` 給狀態列與純文字退路；外部文字先去控制字元。
- `usage.js`：純函式。`contextFill` 把 context 用量換成狀態列的算法（分母是自動壓縮視窗，不是 host 給的 `percent`），存進 `session` 前就換好，所有畫面共用；`shortModel` 給收起行簡短的模型名稱，不自己刪供應商字串（`gpt-5.2-codex` 刪掉後認不出來，Tom 選擇保留完整代號）；另有 token 累計、額度剩餘與花費的文字、context 與權限模式的顯示文字、權限設定說明。
- `agents.js`：純函式。`noteEnded` 記下每個子代理第一次被看到已結束的時間（`agent.list` 沒有結束時間）；`summarizeAgents` 只把 running 與 waiting 算進數量，已結束的列最多 5 筆。
- `feedback.js`：`buildTeamsLink(raw, recipient)` 把使用者輸入轉成 Teams 聊天 deep link（只含輸入文字與分類標籤，長度上限 `LINK_LIMIT`，超過以 code point 截斷並標 `[truncated]`；回傳的 `message` 永遠是完整純文字，供複製），`parseFeedback` 解析 `bug:`／`idea:` 前綴，`composeMessage` 產生帶標籤、清掉 lone surrogate 的訊息文字（連結與「複製內容」共用，只輸入前綴視為空），`parseRecipient` 把收件人限制成單一 email（上限 254 字元），避免夾帶額外參數、也保證連結放得下。收件人來自 `userConfig.feedbackRecipient`，程式碼與測試不得出現真實地址（repo 是公開的，測試用 `example.com`）。表單狀態 `feedback` 是 `register.js` 的記憶體變數，`drawFeedback` 負責畫出；沒設定收件人時只提供複製內容；`recipientStatus` 把設定值分成 `unset`／`invalid`／`ok`（判斷與 `parseRecipient` 一致），`SETUP_STEPS` 等常數是表單裡顯示的設定步驟，只寫維護者名字、不含地址。
- `inputs.js`：`entryFromAppend(e, result)` 把 `session.append` 的列分類成外部輸入或 null；`NOISE` 黑名單每項附原因，沒列的種類照樣顯示；被拒絕的 append（`result.deny`）不算。外部輸入只進 `state.inputs`，不進 `sources`，所以不會進摘要快照。測試 kit 無法端到端觸發 `session.append`，分類邏輯要放在這個純函式裡測。

資料流：事件 hook 先 `await next(e)` 拿原結果，再把觀察寫進 state，最後原樣回傳。`clock.every(1000)` 背景計時器負責 redraw 並呼叫 `summarize()`，後者建快照、claim 排程，再呼叫 `$.model.complete({model:'haiku', maxTokens:512, timeoutMs:15000})`。另一個模型呼叫是 `copyNote()`，只在使用者按「複製為 Markdown」時發生，內容只有那份筆記；筆記不進快照。

改程式時要守住的不變條件（設計理由見 spec）：

- **被動觀察**：不改寫提示、工具結果或權限決定；觀察失敗包在 `try/catch` 裡，不能影響呼叫端。只用 clock、model.complete、session.id/messages/model/usage（唯讀；usage 只用 breakdown summary）、command.register、`agent.list`、`session.cwd`（兩者唯讀）、`state.get`（engine 的 `mode` 與自己的 `ui`）、`state.set`（只寫自己的 `ui`）、`config.list`（只讀 `theme`）、`config.set`（只在使用者按「套用」時改 `darkTheme`／`lightTheme`，見 `docs/decisions/2026-12-24-themes-and-config-writes.md`）、`turn.step`（唯讀取 effort 與 usage）、`ui.focus`（唯讀）、`ui.key`（只收下筆記輸入框的 Enter，其他按鍵原樣放行）、ui（含回饋表單與筆記匯出的 `ui.copy`、dock 收起用的 `ui.status`／`ui.close`，以及 parked 時在 `StatusLine` 原文後接一行）、store（只存 Quick Notes 文字，含兩邊都改過、還沒選的那份；主筆記的 key 與純文字格式不能改，舊版 session 會把其他格式當成讀取失敗）；process 只有一項例外：唯讀的 `git --no-optional-locks rev-parse` 讀取工作樹與分支（範圍與理由見 `docs/decisions/2026-10-26-worktree-agents-process.md`）。不把提示、工具結果或摘要寫進 store、檔案或 http，也不提交主對話提示。validate 的 calls inventory 會反映這點。
- **世代保護**：`epoch` 在 new-prompt 和 session-reset 時加一。模型回應寫回前要核對 `sessionId` 和 `epoch`，晚到的舊回應直接丟掉。排程鎖跨 reset 仍然有效，不能因為世代失效就提早釋放。
- **事件與模型分工**：「動作」「需要你」只由事件產生；「目標」「脈絡」「證據」只來自摘要，不能互相覆寫。`tool.check` 的 `ask` 只算「等待狀態不明」；`AskUserQuestion` 實際 render 才算等你回答；`permission_prompt` 只有在剛好一個執行中工具時才對應成權限等待。
- **clear／resume**：實測不會再觸發 `session.start`，也不保證有 `classic.SessionStart`。`session.end` 記下 `endingSessionId` 後停用，由計時器在 `reconnect()` 輪詢 `session.id()`，看到 ID 改變才恢復並 `restore()`。
- **重建素材**：`restore()` 從 `session.messages()` 重建（沒有穩定 row id，所以自己產生 `e{epoch}-s{n}` 識別），並排除 `<command-name>`／`<local-command>`／`<system-reminder>` 開頭的訊息。
- 子代理事件（帶 `agentId`／`agent_id`）不影響主工作的動作與等待。子代理區塊只讀 `agent.list`，已結束的列依首次看到的時間排序，不依列表位置。

## 開發與發佈

面板標題顯示的版號來自 `hooks/meta.js` 的 `VERSION`，必須和 `.claude-plugin/plugin.json` 的 `version` 一起改。hooks 與測試只能載入 .js/.ts 檔，沒辦法在 `claude plugin test` 裡自動比對這兩處，發版前要手動核對。

改了 hooks 行為就要升版號。Claude Code 的 plugin cache 以版號當目錄名，版號沒變時 `claude plugin update` 不會拉新程式碼（0.4.0 的標題版號與 3 筆上限合併後沒出現，就是漏升版號）。

attention-mod 只在 agent-skills 的 `plugins/attention-mod/` 開發（2026-10-07 起不再使用 subtree，見 `docs/decisions/2026-10-07-single-repo.md`）。`docs/superpowers/` 下舊計畫裡的 `git subtree pull` 步驟是歷史紀錄，不要照做。改完在 agent-skills 提 PR；合併後依序執行 `claude plugin marketplace update tomwangowa`、`claude plugin update attention-mod@tomwangowa`，再重新啟動 Claude Code。

## 測試

測試用 `claude-code/testing` kit。`tests/fixtures.ts` 的 `host(on, options)` 把原生 host 全部 stub 掉，搭配 `mock.clock`，並在 `record` 收集 `models`／`opens`／`prompts`／`commands`；`options.model`、`options.tool`、`options.readMessages` 可注入慢回應、失敗或特定對話。`options.git`、`options.cwd`、`options.agents` 注入工作樹與子代理的讀取；沒有給時子代理區塊隱藏；工作目錄區塊只在第二頁，一定會畫（沒有 git stub 時寫「不是 git 資料夾」）。`options.ui`、`options.configRows`、`options.configSet` 注入上次存的畫面與 `/config` 的讀寫（`record.ui`、`record.configSets`），前兩個可回傳未完成的 promise 模擬卡住；測試的 hook 丟錯只會被跳過，要模擬讀取失敗得回 `{deny}`，fixture 已替 `ui` 處理；測試的 `$` 沒有 `$.state`，要從這裡放值。`options.mode`、`options.step` 注入權限模式與 `turn.step` 的 usage。測試不會真的呼叫模型或執行 Bash。

既有慣例：斷言實際行為，例如模型請求數與時間、`JSON.parse(request.prompt)` 裡的 sources、`mounted.drawn()` 的畫面，不只比對 mock 的回傳字串。新回歸案例先寫出會失敗的測試再修。

## 文件

- `docs/superpowers/specs/2026-10-03-attention-mod-design.md`：Tom 確認過的規格，是實作依據。
- `docs/decisions/`：決策紀錄。例如 2026-10-04 Tom 選擇只拆 JSON 外框，驗證不放寬；要改驗證規則、上限或範圍，先問 Tom。
- `docs/prototype-results.md`：VERIFIED／NOT VERIFIED 清單與真實用量。不要把 NOT VERIFIED 的項目（寬終端機側邊 dock、Desktop 繪製、完整人工授權流程、工作中 `/resume`）講成已驗證。
- `docs/runtime-api.md`：從本機型別整理的 API 契約。

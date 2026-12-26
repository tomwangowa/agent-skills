# attention-mod 0.9.4 Startup Wait Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> 2026-12-26 審查後修正：下文的 `viewKnown` 改成三態的 `viewFrom`，`finishStartup` 拆成 `landView`（一讀到就套用）與 `openAtStart`（等主題後才開面板）。以 spec 與程式為準。

**Goal:** 啟動讀取卡住時不拖住啟動與第二頁，晚到的舊畫面狀態不蓋掉使用者的操作，並修正三處畫面文字。

**Architecture:** `session.start` 同時開始讀畫面狀態與 Claude Code 主題，共用一個 2 秒期限。逾時就結束啟動，晚到的結果由同一個收尾函式處理。「讀到什麼要變成什麼畫面」是 `ui-state.js` 的純函式，時序與 `$` 呼叫留在 `register.js`。

**Tech Stack:** Claude Code mod（function hooks，純 JS）、`claude-code/testing` kit。

**Spec:** `docs/superpowers/specs/2026-12-25-attention-mod-startup-wait-design.md`

## Global Constraints

- 所有路徑相對於 `plugins/attention-mod/`，工作目錄是 worktree `fix-attention-mod-0.9.4`，分支 `fix/attention-mod-0.9.4`。
- 改 `hooks/` 前先載入 `plugin-authoring` skill。
- 期限固定 2000 毫秒，兩個讀取共用，不可先後各等一次。
- 收起或關閉後改設定，面板不能自己打開，中間先 `/clear` 也一樣。
- 畫面狀態在 2 秒內丟錯，照樣開面板；2 秒後丟錯，不開。
- 觀察失敗不能影響呼叫端；不新增任何 `$` 權限（`clock.after` 除外）。
- 程式註解與 JSDoc 用英文，說明原因；畫面文字用繁體中文。
- repo 公開：不寫個人路徑或公司資訊。
- 不逐 task commit。全部完成後跑 completion-gate，問過 Tom 才 commit。
- 每個 task 的測試指令都是 `claude plugin test .`（不支援單檔），基準是 339 pass。

## Review Focus

- 等待中輸入 `/attention`：面板只開一次，2 秒到了不再開第二次。（Task 3）
- 非互動 session（`-p`）的讀取晚到：不開面板。（Task 2）
- 讀取還沒回來就結束 session：晚到的結果不開面板、不丟錯。（Task 2）
- 主題在面板打開後才讀到：馬上換色，不等下一個 tick。（Task 1）
- 晚到的狀態是收起：先給狀態列機會畫彩色列，不立刻釘純文字。（Task 2）

---

### Task 1: 主題讀取共用一個 promise，不拖住第二頁

**Files:**
- Modify: `hooks/register.js`（`readClaudeTheme`、`refreshSession`）
- Test: `tests/panel.test.ts`

**Interfaces:**
- Produces: `readClaudeTheme($): Promise<void>`，永不 reject；進行中的呼叫回傳同一個 promise；讀到後呼叫 `redraw($)`。

- [ ] **Step 1: 寫失敗的測試**（放在 `a theme that cannot be read at start…` 之後）

```ts
test('a theme read that never answers does not stop page two from updating',async($,on)=>{
  let read=()=>[], tokens=1000;
  const h=host(on,{configRows:()=>read(),usage:()=>({startedAt:0,context:{percent:1,tokens,window:200000},rateLimits:[]})});
  await begin($);
  read=()=>deferred().promise;
  await h.clock.advance(5000);
  tokens=50000;
  await h.clock.advance(5000);
  expect(await renderedText(await onPageTwo(await $.ui.mount(paneTarget())))).toContain('50k / 200k');
});

test('only one theme read is open at a time, and its answer recolours without waiting for a tick',{options:WARM},async($,on)=>{
  const held=deferred();
  let reads=0, read=()=>[{key:'theme',value:'light'}];
  const h=host(on,{configRows:()=>{ reads+=1; return read(); }});
  await begin($);
  const pane=await $.ui.mount(paneTarget());
  read=()=>held.promise;
  const before=reads;
  await h.clock.advance(15000);
  expect(reads).toBe(before+1);
  held.resolve([{key:'theme',value:'dark'}]);
  await h.clock.settle();
  expect((await borders(pane))['摘要']).toBe('#ff8c00');
});
```

- [ ] **Step 2: 跑測試**，預期第一個失敗在 `50k / 200k`。第二個若已通過，保留當作回歸測試。
- [ ] **Step 3: 實作**：模組變數 `let themeRead = null`，照 `reconnect()` 的寫法在 `finally` 清掉。`refreshSession` 改成 `void readClaudeTheme($)`。
- [ ] **Step 4: 跑測試**，預期全過。

---

### Task 2: 啟動共用 2 秒期限，晚到的畫面狀態由收尾處理

**Files:**
- Modify: `hooks/ui-state.js`、`hooks/register.js`（`restoreUi`、`session.start`）、`tests/fixtures.ts`
- Test: `tests/ui-state.test.ts`、`tests/lifecycle.test.ts`

**Interfaces:**
- Consumes: Task 1 的 `readClaudeTheme($)`。
- Produces（`ui-state.js`）: `startupView(read, {late, rebound}): PanelView`，`read` 是 `{kind:'stored', value} | {kind:'none'} | {kind:'failed'}`。
- Produces（`register.js`）:
  - `STARTUP_WAIT_MS = 2000`
  - `let viewKnown = true`：`session.start` 開始讀取時設為 false，套用結果後設為 true。
  - `readUi($): Promise<read>`，永不 reject。
  - `settledWithin($, work, ms): Promise<boolean>`，用 `$.clock.after`；`work` 先完成就 `cancel()`。
  - `finishStartup($, read, {late, startedIn, isInteractive}): Promise<void>`，準時與晚到共用。

- [ ] **Step 1: fixture**：`tests/fixtures.ts` 的 `state.get` `ui` 改成 async，並 `await record.ui()`。跑測試，預期仍是全過。

- [ ] **Step 2: 純函式的失敗測試**

```ts
test('what a startup read of the view turns into', () => {
  const stored = {kind:'stored', value:{parked:true, page:2}};
  const shut = {...INITIAL_UI, closed:true};
  expect(startupView(stored, {late:false, rebound:false})).toEqual({parked:true, closed:false, collapsed:false, page:2});
  expect(startupView(stored, {late:true, rebound:true})).toEqual({parked:true, closed:false, collapsed:false, page:2});
  expect(startupView({kind:'none'}, {late:true, rebound:false})).toEqual(INITIAL_UI);
  expect(startupView({kind:'none'}, {late:true, rebound:true})).toEqual(shut);
  expect(startupView({kind:'failed'}, {late:false, rebound:false})).toEqual(INITIAL_UI);
  expect(startupView({kind:'failed'}, {late:true, rebound:false})).toEqual(shut);
});
```

- [ ] **Step 3: 時序的失敗測試**（`lifecycle.test.ts`）。共用工具：

```ts
const deferred=()=>{ let resolve,reject; const promise=new Promise((a,b)=>{ resolve=a; reject=b; }); return {promise,resolve,reject}; };
/** Starts the session and moves past the startup wait while a read is still open. */
const beginLate=async($,h,e={})=>{ const started=$.session.start({cwd:'/fixture',surface:'terminal',isInteractive:true,...e}); await h.clock.settle(); await h.clock.advance(2000); await started; };
```

| 測試名稱 | 安排 | 斷言 |
|---|---|---|
| `a theme read that never answers opens the panel after two seconds` | `configRows` 不回 | 推進 1999 毫秒時 `opens` 為 0，再 1 毫秒為 1 |
| `a view read that never answers ends the start without opening the panel` | `ui` 不回 | `beginLate` 會結束，`opens` 為 0 |
| `two hung reads share one two-second wait` | 兩個都不回 | `beginLate` 推進 2000 毫秒就結束 |
| `a late view that was open opens the panel` | 晚到 `view({page:2})` | `opens` 為 1，畫面含 `● 更多` |
| `a late view that was folded stays folded and waits for the status line` | 晚到 `view({parked:true})` | `opens` 為 0；推進 1 秒後 `statuses` 只有 `[undefined]`；掛上 `statusLine` 後最後一列含 `claude-haiku-5-5` |
| `a late view that was closed stays closed` | 晚到 `view({closed:true})` | `opens` 為 0 |
| `a late answer that nothing was stored opens the panel` | 晚到 `undefined` | `opens` 為 1 |
| `a view read that fails late leaves the panel closed` | 晚到 reject | `opens` 為 0，`record.ui` 沒有被寫入 |
| `a late view does not open a panel without a person` | `isInteractive:false`，晚到 `view({})` | `opens` 為 0 |
| `a late view after the session ended opens nothing` | `beginLate` 後 `$.session.end({reason:'other',sessionId:'session-one'})`，再晚到 `view({})` | `opens` 為 0 |

- [ ] **Step 4: 跑測試**，預期新測試失敗。卡住的案例會是逾時，不是斷言失敗。
- [ ] **Step 5: 實作** `startupView`、`readUi`、`settledWithin`、`finishStartup`，移除 `restoreUi`。`finishStartup` 的規則：
  1. `viewKnown` 已經是 true（使用者操作過）就直接結束。
  2. `rebound` 是 `state.sessionId !== startedIn`。套用 `startupView`，再設 `viewKnown = true`。
  3. `kind` 是 `stored` 時 `void refreshSession($)`；`late || rebound` 時再 `void saveUi($)`。
  4. 結果是 `parked` 時清一次 `$.ui.status(undefined)`，設 `parkedTick = ticks`、`rowDrawnTick = -Infinity`。
  5. `redraw($)`。沒有 `closed`、沒有 `parked`、`state.enabled` 而且 `isInteractive` 才 `ui.open`。
- [ ] **Step 6: `session.start` 接線**：兩個讀取同時開始，`settledWithin` 等 `Promise.all`。期限到時，畫面狀態已讀到就以 `late:false` 收尾，還沒讀到就 `void` 接上 `late:true` 的收尾。晚到的收尾要自己接住例外。
- [ ] **Step 7: 跑測試**，預期全過，包含既有的 `a stored view that cannot be read opens the panel as usual`。

---

### Task 3: 使用者的操作優先，`/clear` 不存下未知的狀態

**Files:**
- Modify: `hooks/register.js`（`saveUi`、`setPage`、`park`、inline toggle、`command.run`、`ui.close`）
- Test: `tests/lifecycle.test.ts`

**Interfaces:**
- Consumes: Task 2 的 `viewKnown`、`finishStartup`、`beginLate`、`deferred`。
- Produces: `viewChanged($): void`，設 `viewKnown = true` 後呼叫 `saveUi($)`。上述五個操作點改呼叫它；`rebind()` 與 `applyTheme` 繼續直接呼叫 `saveUi`。

- [ ] **Step 1: 寫失敗的測試**

| 測試名稱 | 安排 | 斷言 |
|---|---|---|
| `/attention during the startup wait opens the panel once and wins over the stored view` | `ui` 不回；推進 500 毫秒後執行 `/attention 2`；推進到 2000 毫秒；晚到 `view({closed:true,page:3})` | `opens` 為 1；`record.ui` 是 `{closed:false,page:2}`；畫面含 `● 更多` |
| `a page turned after the wait is not put back by a late view` | `beginLate` 後掛 inline 面板、按 `page-2`；晚到 `view({page:3})` | 畫面含 `● 更多`，`opens` 為 0 |
| `/clear before the view is known stores it as closed, and the late view replaces that` | `beginLate` 後 `/clear` 換到 `session-two`，推進 1 秒；晚到 `view({parked:true})` | 晚到前 `record.ui.closed` 為 true；晚到後是 `{parked:true,closed:false}`，`opens` 為 0 |
| `/clear before the view is known, then nothing stored, keeps the panel closed` | 同上，晚到 `undefined` | `opens` 為 0，`record.ui.closed` 為 true |

- [ ] **Step 2: 跑測試**，預期失敗。
- [ ] **Step 3: 實作**：`saveUi` 寫入的 `closed` 改成 `closed || !viewKnown`；新增 `viewChanged` 並換掉五個操作點。`park()` 與 `/attention` 要在第一個 `await` 之前標記。
- [ ] **Step 4: 跑測試**，預期全過。

---

### Task 4: 三處畫面文字

**Files:**
- Modify: `hooks/preview.js`、`hooks/worktree.js`、`hooks/register.js`（`applyTheme`）
- Test: `tests/preview.test.ts`、`tests/worktree.test.ts`、`tests/panel.test.ts`、`tests/notes-panel.test.ts`

- [ ] **Step 1: 改既有斷言**
  - `preview.test.ts`：`深色使用中：預設（依 Claude Code 主題 dark-ansi）`、`淺色使用中：預設（依設定）`；加一個 `darkTheme:'暖流'` 的案例，預期 `深色使用中：暖流（依 Claude Code 主題 dark-ansi）`。
  - `panel.test.ts` 的 Theme 頁：`深色使用中：預設（依 Claude Code 主題 dark-ansi）`。
  - `worktree.test.ts`：`branch:'讀取中'`。
  - `panel.test.ts` 換目錄的測試：`toContain('分支：讀取中')`。
  - `panel.test.ts` 與 `notes-panel.test.ts` 的兩個 `not.toContain('待下一回合更新')`：改成 `not.toContain('分支：讀取中')`。
- [ ] **Step 2: 新測試** `applying while a note is being written asks for another press`（`panel.test.ts`）：用 `storeWrite` 擋住寫入，在 `/attention 4` 輸入後按 `page-3`，再按 `apply-暖流`。預期 `configSets` 為空，畫面含 `Quick Notes 正在存檔，請再按一次「套用」`。放行寫入後再按一次，`configSets` 有一筆。既有的寫入失敗測試不改，仍要看到 `Quick Notes 有文字還沒存好`。
- [ ] **Step 3: 跑測試**，預期上述失敗。
- [ ] **Step 4: 實作**：`heading` 用 `settings[field]`；`worktreeView` 換字；`applyTheme` 只在 `notes.saveError === null` 時用新提示。
- [ ] **Step 5: 跑測試**，預期全過。

---

### Task 5: 補 handoff 列的測試缺口

**Files:**
- Test: `tests/panel.test.ts`、`tests/lifecycle.test.ts`、`tests/integration.test.ts`（註解）

這些行為已經存在，所以測試一寫就會過。每一個都要暫時改壞對應的程式，確認測試會失敗，再還原；還原後用 `git diff` 確認 `hooks/` 沒有殘留。

- [ ] `a refused write can be tried again`：第一次 `configSet` 回 `{deny}`，第二次成功；`configSets` 為 2 筆，錯誤文字消失。
- [ ] `the view is stored before the setting is written`：進 Theme 頁後設 `h.record.ui=undefined`，在 `configSet` 裡記下當時的 `h.record.ui`；預期 `page` 為 3。
- [ ] `an unsaved note is stored before the setting is written`：在 `configSet` 裡記下當時的 `h.record.sets`；預期已含輸入的文字。輸入後要停在不會先觸發存檔的路徑：以 `/attention 4` 輸入，按 `page-3` 的寫入用 `storeWrite` 讓第一次失敗，再按「套用」。
- [ ] `the panel waits for the theme before it opens`：`configRows` 擋住時 `opens` 為 0，放行後不推進時間就變成 1。
- [ ] `the Theme page in the dock uses the shades of the dock`：`{background:'淺色',lightTheme:'暖流'}`，Claude Code 主題 `dark-ansi`；`暖流 ` 名稱在 dock 是 `#ff8c00`，inline 是 `#b24a00`。
- [ ] 原生 ×：在測試裡試 `$.ui.close({id:'attention-mod'})`。能觸發 hook 就加 `closing the panel by hand is stored`（預期 `record.ui.closed` 為 true），並刪掉 `integration.test.ts` 的舊註解；不能就保留註解，在 Task 6 記為 NOT VERIFIED。

---

### Task 6: 文件、版號與驗證

**Files:**
- Modify: `hooks/meta.js`、`.claude-plugin/plugin.json`、`hooks/register.js`（JSDoc）、`.claude/CLAUDE.md`、`README.md`、`docs/runtime-api.md`、`docs/prototype-results.md`、spec 列的三份舊設計
- Test: `tests/view.test.ts`、`tests/integration.test.ts`（版號）

- [ ] **Step 1: 版號**：`meta.js`、`plugin.json` 與 4 個標題斷言改成 0.9.4。
- [ ] **Step 2: 文件**：照 spec「文件」一節逐項改。README 加在「改這些設定時 Claude Code 會重載外掛」那組列點。`runtime-api.md` 補 `$.clock.after`，並更新 `config.list` 的說明。
- [ ] **Step 3: 搜尋殘留**：`grep -rn "待下一回合更新\|目前背景：\|0\.9\.3" hooks tests README.md .claude .claude-plugin docs`。只允許歷史紀錄、已加註的舊設計，以及本次 spec 與 plan。
- [ ] **Step 4: 自動驗證**：`claude plugin test .` 全過；`claude plugin validate --strict .` 通過，calls inventory 只多 `clock.after`。
- [ ] **Step 5: 實機**：用 `claude --plugin-dir` 載入，由 Tom 確認 dock 收起、inline 收起、× 關閉後改設定，面板都不會自己打開；三種都再試一次先 `/clear`。結果記進 `prototype-results.md`，讀取卡住的情況寫明只有自動測試。
- [ ] **Step 6: 收尾**：載入 completion-gate，問 Tom 審查在哪裡跑，再問是否 commit：`fix(attention-mod): bound the startup reads and keep late state from undoing the person (0.9.4)`。

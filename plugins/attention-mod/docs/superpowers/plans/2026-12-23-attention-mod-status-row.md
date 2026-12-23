# attention-mod 0.7.0 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 收起時用一行彩色文字顯示 model、effort、branch、目錄、context；第二頁補上目錄、branch、permissions mode、context、token 與花費。

**Architecture:** 格式化邏輯放在兩個新的純函式模組（`statusline.js`、`usage.js`），狀態與 `$` 呼叫仍全部在 `register.js`。收起行由 `StatusLine` render hook 畫，畫不出來才用 `$.ui.status`。

**Tech Stack:** Claude Code Mod（function hooks）、`claude-code/testing`。改 `hooks/` 前先載入 `plugin-authoring` skill。

**Spec:** `docs/superpowers/specs/2026-12-23-attention-mod-status-row-design.md`

所有路徑相對於 `plugins/attention-mod/`，指令也在那裡跑。

## Global Constraints

- 版本 `0.7.0`（`.claude-plugin/plugin.json` 與 `hooks/meta.js` 一起改）；目標版本 Claude Code 2.1.357。
- 被動觀察：所有讀取唯讀，失敗包在 `try/catch`；不改設定、不改模式、不提交提示。
- `$` 只能傳給檔案最上層宣告的函式（loader 的限制，`validate` 會擋）。
- 讀不到的值：第二頁寫 `未知`，收起行省略該欄。
- 顏色：model 青、effort 暗、branch 洋紅、目錄預設色粗體、context 綠 `<60`／黃 `60–79`／紅 `≥80`、`需要你` 黃色粗體、分隔線與行尾提示暗色。
- commit 前照 completion-gate 做 L1 檢查，**Tom 同意後才 commit**。
- 基準（2026-12-23）：`claude plugin test .` 211 pass、0 fail；`claude plugin validate --strict .` 通過。

## Review Focus

1. branch 或資料夾名含 ESC、換行：不能污染狀態列。（Task 1）
2. 使用者的狀態列已占滿 `maxRows`：改用純文字行，兩者不同時出現。（Task 4）
3. `/clear` 時舊對話的回應晚到：token 不能加到新對話。（Task 3）
4. 讀 permissions mode 丟例外或沒有值：顯示 `未知`，面板其他部分照常。（Task 3）
5. 視窗很窄、branch 很長：`需要你` 排第一、提示排最後，被切的是提示。（Task 1）

---

### Task 0：提交 spec 與 plan

- [ ] 提出 commit：`docs(attention-mod): add 0.7.0 status row spec and plan`（只含 `docs/superpowers/` 下這兩個檔案）

---

### Task 1：收起行的欄位與上色

**Files:** Create `hooks/statusline.js`、`tests/statusline.test.ts`；Modify `hooks/theme.js`、`tests/theme.test.ts`

**Interfaces — Produces:**
- `stripControls(text: string): string`：移除 `\x00-\x1f` 與 `\x7f-\x9f`
- `contextTone(percent: number): 'success'|'warning'|'danger'`
- `statusSegments(facts, {hint: boolean}): Segment[]`，`facts = {waiting, model, effort, branch, cwd, percent}`（沒有就是 `null`）
- `Segment = {key, text, tone: string|null, bold?: true, dim?: true, note?: string}`；`key` 依序為 `waiting, model, branch, dir, context, hint`；effort 放在 model 的 `note`
- `segmentsText(segments): string`、`segmentsAnsi(segments): string`
- `colorFor('model') === 'cyan'`、`colorFor('branch') === 'magenta'`

- [ ] **Step 1：寫失敗測試**

```ts
const full = {waiting:'有問題等你回答', model:'claude-opus-5-6', effort:'high', branch:'main', cwd:'/a/agent-skills', percent:12};
test('fields come in order and plain text joins them', () => {
  expect(statusSegments(full,{hint:true}).map(s=>s.key)).toEqual(['waiting','model','branch','dir','context','hint']);
  expect(segmentsText(statusSegments(full,{hint:true}))).toBe('需要你：有問題等你回答 | claude-opus-5-6 (high) | main | agent-skills | ctx 12% | /attention 打開面板');
});
test('missing values drop their field', () => {
  expect(segmentsText(statusSegments({waiting:null,model:'m',effort:null,branch:null,cwd:'/a/b',percent:null},{hint:false}))).toBe('m | b');
});
test('context colour thresholds', () => { expect([59,60,79,80].map(contextTone)).toEqual(['success','warning','warning','danger']); });
test('control characters never reach the line', () => {
  const out = segmentsText(statusSegments({...full, branch:'a\u001b[31mb\nc', cwd:'/x/d\u0007e'},{hint:false}));
  expect(out).not.toMatch(/[\u0000-\u001f\u007f-\u009f]/);
});
test('ansi colours each field and resets after it', () => {
  const out = segmentsAnsi(statusSegments(full,{hint:true}));
  for (const code of ['\u001b[33m','\u001b[36m','\u001b[35m','\u001b[32m']) expect(out).toContain(code);
});
```

- [ ] **Step 2：** `claude plugin test .`，預期新測試因找不到模組而失敗。
- [ ] **Step 3：** 實作。`dir` 取 cwd 最後一段（`/` 就顯示 `/`），`tone:null`、`bold`。SGR：cyan 36、magenta 35、green 32、yellow 33、red 31、bold 1、dim 2、reset 0。`theme.js` 的 `COLORS` 加 `model`、`branch`。
- [ ] **Step 4：** `claude plugin test .`，預期全部通過。
- [ ] **Step 5：** 提出 commit：`feat(attention-mod): add status row formatting`

### Task 2：branch 在任何目錄都顯示

**Files:** Modify `hooks/worktree.js`、`hooks/register.js`（`turn.complete`）、`tests/worktree.test.ts`、`tests/panel.test.ts`

**Interfaces — Produces:**
- `parseWorktree(stdout, 128)`：第一行以 `/` 開頭 → `{state:'unborn', branch:null, detached:false, commonDir:null}`；否則仍是 `not-git`
- `worktreeView(read, cwd)`：`main`、`linked` 都回 `{path, branch}`；`not-git` → branch `不是 git 資料夾`；`unborn` → `尚無 commit`
- `rowBranch(read, cwd): string|null`：只在讀取目錄等於 `cwd` 且是 `main`／`linked` 時回 branch 名或 `分離 HEAD`

- [ ] **Step 1：** 改測試。`worktreeView shows nothing … outside a linked worktree` 只保留「沒有 read／沒有 cwd」兩個 `null`，另加：

```ts
expect(parseWorktree('/r/.git\n/r/.git\nHEAD\n',128)).toEqual({state:'unborn',branch:null,detached:false,commonDir:null});
expect(worktreeView({cwd:CWD,state:'main',branch:'main',detached:false},CWD)).toEqual({path:CWD,branch:'main'});
expect(rowBranch(linkedRead(),'/elsewhere')).toBeNull();
```

`panel.test.ts`：`the main checkout shows no worktree row` 改成斷言畫面含 `main`；`without git or subagent answers…` 改成斷言含 `不是 git 資料夾`。新增一個測試：`turn.complete`（主迴圈）後 git 呼叫數加一，帶 `agentId` 的不加。

- [ ] **Step 2：** 跑測試，預期上述案例失敗。
- [ ] **Step 3：** 實作；第二頁的 `路徑` 標籤改成 `工作目錄`。`turn.complete` 在 `!e.agentId` 時 `void readBranch($)`。
- [ ] **Step 4：** 跑測試，全部通過（其他因 `路徑` 改名而失敗的斷言一併改）。
- [ ] **Step 5：** 提出 commit：`feat(attention-mod): show branch in every directory`

### Task 3：第二頁的 permissions mode、context、token、花費

**Files:** Create `hooks/usage.js`、`tests/usage.test.ts`；Modify `hooks/view.js`、`hooks/register.js`、`tests/fixtures.ts`、`tests/view.test.ts`、`tests/panel.test.ts`

**Interfaces — Produces:**
- `usage.js`：`EMPTY_TOKENS = {input:0, output:0, cacheRead:0, cacheWrite:0}`、`addUsage(total, turnUsage): total`（欄位 `input_tokens`、`output_tokens`、`cache_read_input_tokens`、`cache_creation_input_tokens`；`null` 原樣回傳）、`formatTokens(n)`（`<1000` 原數；`<10000` 一位小數的 k，`.0` 省略；其餘取整數 k，取整後到 1000k 改用 M，一位小數、`.0` 省略）、`formatContext({percent,tokens,window})`（`12%（24k / 200k）`，缺值 `未知`）、`modeLabel(mode)`（`default` → `default（Manual）`，缺值 `未知`）、`PERMISSION_HELP: string[]`（spec 第二頁那三行）
- `register.js` 的 `session` 加 `mode`、`context`、`cost`、`tokens`
- section 的 `expandable` 改成 `toggle: {id, expanded, open, close}`，`id` 是 `agents` 或 `permissionHelp`；按鈕 key `toggle-${id}`（子代理的 `toggle-agents` 不變）
- `paneRows` 的 extras 加 `permissionExpanded: boolean`；展開狀態跟 `agentsExpanded` 一樣只存在記憶體
- `PAGE_SECTIONS[2] = ['worktree','model','permission','tokens','usage']`
- fixtures：`options.mode`（值或丟例外的函式），stub 為 `on('state.get',{plugin:'engine',key:'mode'},()=>({value:{value:options.mode ?? 'default',version:1}}))`

- [ ] **Step 1：** 寫失敗測試。`usage.test.ts` 覆蓋上面每個函式的範例值，`formatTokens` 斷言 `[999,1000,1234,24123,999999,1500000]` → `['999','1k','1.2k','24k','1M','1.5M']`。`panel.test.ts`：
  - `page two shows the mode with the Shift+Tab hint`：畫面含 `plan`、`Shift+Tab 切換`，不含 `permissions.defaultMode`；按 `toggle-permissionHelp` 後含 `permissions.defaultMode` 與 `--permission-mode`。
  - `a failed mode read says unknown`：`state.get` 丟例外，畫面含 `未知`，且仍含模型名稱。
  - `tokens add up across the main loop and subagents, and reset on clear`：兩次 `turn.step`（一次帶 `agentId`）回 `usage`，畫面是總和；`/clear` 後歸零。
  - `a step that lands after a session reset is not counted`：`turn.step` 進行中換 session id，結果不計入。
  - `the first step after /clear is counted even before the new id is bound`：step 開始時 `sessionId` 還是 `BETWEEN_SESSIONS`，回來時已綁新 id，算進新對話。
  - `an unreadable directory says unknown`：`session.cwd` 丟例外，第二頁的工作目錄與 branch 都是 `未知`，區塊不消失。
  - `context and cost come from session.usage`：`context:{percent:12,tokens:24000,window:200000}`、`cost:{usd:1.234}` → `12%（24k / 200k）`、`$1.23`。
- [ ] **Step 2：** 跑測試，預期失敗。
- [ ] **Step 3：** 實作。`mode` 在 `refreshPanel` 每 tick 讀（`$.state.get({plugin:'engine',key:'mode'})` 的 `.value`），有自己的 in-flight 旗標，失敗設 `null`。第二頁在 `worktreeView` 回 `null` 時仍畫出工作目錄區塊，缺的值寫 `未知`。`context`、`cost` 在 `refreshSession` 讀，用 `usage.context.percent/tokens/window`，不用 `breakdown.percentage`。`turn.step` 在 `yield* next(e)` 前記下 `state.sessionId`，回來相同才 `addUsage`；開始時是 `UNKNOWN_SESSION` 或 `BETWEEN_SESSIONS` 的，算進回來時綁定的對話（比照 `session.append` 的 `unbound`）。session-reset 時 `tokens` 歸零。`tokens` 區塊附註 `面板載入、/clear 或 /resume 起累計`。`drawDock` 與 `drawInlineSections` 都畫 `toggle` 按鈕和附註。
- [ ] **Step 4：** `claude plugin test .` 全部通過；`claude plugin validate --strict .` 通過。
- [ ] **Step 5：** 提出 commit：`feat(attention-mod): show permissions, context and token usage`

### Task 4：收起行畫在狀態列

**Files:** Modify `hooks/register.js`、`tests/fixtures.ts`、`tests/panel.test.ts`、`tests/lifecycle.test.ts`

**Interfaces — Consumes:** Task 1 的 `statusSegments`／`segmentsAnsi`／`segmentsText`、Task 2 的 `rowBranch`、Task 3 的 `session.context`。
**Produces:** `statusFacts()`（`waiting` 在 `state.waits.length` 時取 `collapsedLine(paneRows(state, now)).text`）。

畫與退回的規則（兩個 tick 數判斷，不能只靠介面種類）：

```js
// StatusLine hook, only while parked
const rows = base ? base.replace(/\n+$/, '').split('\n').length : 0;
if (rows + 1 > e.props.maxRows) return next(e);
const kept = (base ?? '').replace(/\n+$/, '');
const row = '\u001b[0m' + segmentsAnsi(statusSegments(statusFacts(), {hint: true}));
rowDrawnTick = ticks;
// next() once, with kept ? `${kept}\n${row}` : row. Build the string inside try; on failure next(e) unchanged.

// called from redraw(), only while parked
if (ticks - rowDrawnTick <= 1) /* clear $.ui.status if this mod pinned it */;
else if (ticks - parkedTick >= 2) /* pin segmentsText(...) */;
```

- [ ] **Step 1：** fixtures 的 `ui.render` stub 對 `StatusLine` 記下 `e.props.text` 到 `record.statusLines`。寫失敗測試：
  - `parked: the row is appended under the person's line`：文字以原文開頭、第二行含模型名與 `/attention 打開面板`。
  - `parked with no status line: the row stands alone`（`text:null`）。
  - `not parked: the line is untouched`。
  - `parked but never asked: plain text is pinned after two ticks`。
  - `no room: maxRows 2 with a two-line status keeps it untouched and pins plain text`。
  - `the row and the pinned text are never both on screen`：先釘住純文字，再 mount `StatusLine`，下一個 tick `record.statuses.at(-1)` 是 `undefined`。
  - `/attention clears both`。
  - `inline collapsed draws the coloured fields without the hint`。
- [ ] **Step 2：** 跑測試，預期失敗。
- [ ] **Step 3：** 實作。`park()` 設 `parkedTick = ticks`、`rowDrawnTick = -Infinity`，呼叫 `refreshSession($)` 後 `redraw($)`。`/attention` 解除 parked 後也要 `redraw($)`。舊的 `（輸入 /attention 展開）` 移除，相關斷言改掉。inline 收起用 `Text` 逐欄上色（`colorFor(tone)`），`hint:false`。
- [ ] **Step 4：** `claude plugin test .`、`validate --strict .` 通過。
- [ ] **Step 5：** 提出 commit：`feat(attention-mod): colour the collapsed row in the status line`

### Task 5：版本與文件

**Files:** Modify `.claude-plugin/plugin.json`、`hooks/meta.js`、`.claude/CLAUDE.md`、`docs/runtime-api.md`、`docs/prototype-results.md`、`README.md`

- [ ] **Step 1：** 版本改 `0.7.0`。
- [ ] **Step 2：** `CLAUDE.md`：目標版本 2.1.357；允許清單加 `$.state.get`（engine `mode`）與 `StatusLine` render；架構列出兩個新模組，並改掉過時的描述（`park()` 用 `$.ui.status` 釘狀態、`collapsedLine`、`worktreeView`、第二頁區塊、`turn.step` 只取 effort）。`prototype-results.md`：加上 spec 試驗結果的已驗證與未驗證項目。`runtime-api.md`：記兩個新介面與 spec 的試驗結果。`README.md`：版本需求、收起行、第二頁欄位、花費含摘要費用、token 從面板載入或 `/clear` 起算。
- [ ] **Step 3：** `claude plugin test .`、`claude plugin validate --strict .`；`grep -rn '0\.6\.1\|2\.1\.312' README.md .claude hooks .claude-plugin` 沒有殘留；在 repo 根目錄 `git grep` `attention-mod` 搭配舊版號，`docs/validation/` 是歷史證據不改。
- [ ] **Step 4：** 真機檢查（Tom）：`claude --plugin-dir "$PWD"`，收起面板看顏色、按 `Shift+Tab`、拉窄視窗，再觸發一次提問或授權對話框，看彩色行和 `⚠` 純文字會不會同時出現。先停用已安裝的版本，避免兩個面板。
- [ ] **Step 5：** 提出 commit：`docs(attention-mod): release 0.7.0`

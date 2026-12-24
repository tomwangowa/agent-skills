# attention-mod 0.8.0 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 面板與收起行可以換 theme（`預設`、`暖流`），能預覽與套用；收起行顯示額度剩餘或估計花費。

**Architecture:** theme 是純資料，由 `theme.js` 依設定與背景算出，再當參數傳給繪圖函式。收起行先算成逐段樣式（run），三種輸出共用。會因重載而消失的畫面狀態改存 `$.state`。

**Tech Stack:** Claude Code Mod（function hooks）、`claude-code/testing`。改 `hooks/` 前先載入 `plugin-authoring` skill。

**Spec:** `docs/superpowers/specs/2026-12-24-attention-mod-themes-design.md`（色碼、選項、門檻都以它為準）

所有路徑相對於 `plugins/attention-mod/`，指令也在那裡跑。

## Global Constraints

- 目標版本 Claude Code 2.1.357；mod 版本 `0.8.0`。不加任何相依套件。
- 選項文字一字不差：`預設`、`暖流`、`自動`、`深色`、`淺色`、`跟著 theme`、`‹‹‹`、`<<`、`/`、`|`、`~~`。
- `$.config.set` 只能由套用按鈕呼叫，key 只能是本 mod 的 `darkTheme`、`lightTheme`。
- `$` 只能傳給檔案最上層宣告的函式。render hook 不寫 `$.state`。
- 既有斷言只准改 spec「測試」列出的那些。`colorFor(tone)` 維持單一參數：既有測試用 `.map(colorFor)`，第二個參數會收到索引。
- repo 是公開的：不寫公司名稱、內部標價、端點名稱；`暖流` 只描述配色。
- commit 前照 completion-gate 檢查，**Tom 同意後才 commit**。
- 基準（2026-12-24）：`claude plugin test .` 249 pass、0 fail；`claude plugin validate --strict .` 通過。

## Review Focus

1. 按「套用」時面板正收起或關閉（從 `/config` 改）：重載後不能自己打開。（Task 5）
2. 快速連按兩個套用按鈕：只送出一次，不會互相覆蓋。（Task 6）
3. `percentUsed` 超過 100 或不是數字：顯示 0% 或省略，不出現負數或 `NaN`。（Task 3）
4. branch 含 ESC 或換行、或拒絕原因含控制字元：不污染色塊與面板。（Task 2、6）
5. 只有 gateway 的 `spend_limit`、沒有 5h／7d：收起行顯示花費，不是空白。（Task 3）

---

### Task 1: 試驗（不進 repo）

**Files:** scratchpad 的 `theme-poc/`，用 `claude --plugin-dir` 載入。

- [ ] **Step 1:** 做一個小 mod：面板畫 hex 的 `color`、`backgroundColor`、`borderColor`；狀態列畫 `38;2`／`48;2` SGR；面板印出 `$.config.list()` 的 `theme` 值與本 mod 各設定的 `key`；一顆按鈕把計數寫進 `$.state` 後呼叫 `$.config.set` 改自己的設定。
- [ ] **Step 2:** 在 `dark-ansi` 主題下跑，確認 spec「實作前的試驗」各項。記錄設定的實際 key、重載後計數是否還在、重新啟動與 `--resume` 後是否還在、`session.start` 是否再次觸發，以及面板打開時重載會不會觸發 `ui.close`。
- [ ] **Step 3:** 在 Tom 平常的啟動方式下確認寫入的值真的生效。以另一份設定檔啟動的情況不測，記為 NOT VERIFIED（Tom 2026-12-24 決定：很少人會切換）。
- [ ] **Step 4:** 請 Tom 在平常的終端機與 macOS 內建終端機各看一次顏色。
- [ ] **Step 5:** 試驗會寫入 Tom 真正的設定檔：先記下它加了什麼並告訴 Tom，結束後移除那幾行，用 `diff` 確認其他內容沒變。
- [ ] **Step 6:** 結果寫進 `docs/prototype-results.md`，分 VERIFIED 與 NOT VERIFIED。任一項失敗就停下來告訴 Tom，照 spec 的備案調整後再繼續。

### Task 2: Theme 資料與收起行樣式

**Files:**
- Modify: `hooks/theme.js`, `hooks/statusline.js`
- Test: `tests/theme.test.ts`, `tests/statusline.test.ts`

**Interfaces — Produces:**
- `THEME_NAMES: ['預設','暖流']`
- `settingsFrom(options) -> {darkTheme, lightTheme, background, separator}`；無效值換成預設值
- `resolveBackground(setting, claudeTheme) -> {background:'dark'|'light', dock:'dark'|'light', reason:string}`；`dock` 只看 `claudeTheme`，判斷不出來時等於 `background`；`reason` 是 `依設定`、`依 Claude Code 主題 <名稱>` 或 `無法判斷，當成深色`
- `buildTheme(name, background, separatorSetting) -> Theme`
- `activeTheme(settings, background, variant = background) -> Theme`；`background` 決定用哪個 theme，`variant` 決定深淺版
- `DEFAULT_THEME = buildTheme('預設','dark','跟著 theme')`
- `Theme = {name, separator, colors:{[tone]:color}, blocks:null | {fields, tones, note, separator}}`
- `toneColor(theme, tone) -> string | undefined`
- `styleRow(segments, theme = DEFAULT_THEME) -> Run[]`，`Run = {text, color?, background?, bold?, dim?}`
- `segmentsAnsi(segments, theme = DEFAULT_THEME)`、`segmentsText(segments, theme = DEFAULT_THEME)`

- [ ] **Step 1: 寫會失敗的測試**

```ts
// theme.test.ts
expect(settingsFrom({darkTheme:'nope'})).toEqual({darkTheme:'預設',lightTheme:'預設',background:'自動',separator:'跟著 theme'});
expect(['dark-ansi','light','auto',null].map(t=>resolveBackground('自動',t).background)).toEqual(['dark','light','dark','dark']);
expect(resolveBackground('淺色','dark')).toEqual({background:'light',dock:'dark',reason:'依設定'});
expect(resolveBackground('淺色','auto').dock).toBe('light');
expect(toneColor(buildTheme('暖流','dark','跟著 theme'),'accent')).toBe('#ff8c00');
expect(toneColor(buildTheme('暖流','light','跟著 theme'),'accent')).toBe('#b24a00');
for (const name of THEME_NAMES) expect(toneColor(buildTheme(name,'light','跟著 theme'),'warning')).toBe('yellow');
expect([buildTheme('預設','dark','跟著 theme').separator, buildTheme('暖流','dark','跟著 theme').separator, buildTheme('預設','dark','~~').separator]).toEqual(['|','‹‹‹','~~']);

// statusline.test.ts，warm = buildTheme('暖流','dark','跟著 theme')
const runs = styleRow(statusSegments(full,{hint:true}), warm);
expect(runs.map(r=>r.text).join('')).toBe(' 需要你：有問題等你回答  ‹‹‹  claude-opus-5-6 (high)  ‹‹‹  agent-skills  ‹‹‹  main  ‹‹‹  ctx 12%  /attention 打開面板');
expect(runs.find(r=>r.text.includes('main'))).toMatchObject({color:'#000000',background:'#ffffff'});
expect(runs.at(-1)).toEqual({text:' /attention 打開面板',dim:true});
expect(segmentsAnsi(statusSegments(full,{hint:false}),warm)).toContain('\u001b[38;2;0;0;0;48;2;255;255;255m');
expect(segmentsText(statusSegments(full,{hint:false}),warm)).toBe('需要你：有問題等你回答 ‹‹‹ claude-opus-5-6 (high) ‹‹‹ agent-skills ‹‹‹ main ‹‹‹ ctx 12%');
```

  另加兩個測試：淺色版 branch 底色是 `#ffe0b0`；拿掉 branch 後其他欄位的顏色不變。branch 為 `a\u001b[31mb\nc` 時，所有 run 的 `text` 都不含控制字元。
- [ ] **Step 2:** `claude plugin test .`，預期新測試因函式不存在而失敗。
- [ ] **Step 3:** 實作。`segmentsAnsi` 由 `styleRow` 產生；SGR 順序是字色、底色、粗體、暗色，讓既有的 `33;1` 斷言成立。`segmentsText` 直接接欄位文字，不帶色塊的留白。
- [ ] **Step 4:** 再跑一次，預期全數通過，既有斷言沒有改動。
- [ ] **Step 5:** Commit：`feat(attention-mod): add theme data and themed row styles`

### Task 3: 額度與花費欄位

**Files:**
- Modify: `hooks/statusline.js`, `hooks/usage.js`, `hooks/view.js`, `hooks/register.js`（`statusFacts`）
- Test: `tests/statusline.test.ts`, `tests/usage.test.ts`, `tests/view.test.ts:223`, `tests/session.test.ts:82,83,94`

**Interfaces — Produces:**
- `percentLeft(percentUsed) -> number | null`、`quotaTone(left) -> 'success'|'warning'|'danger'`、`formatCost(cost) -> string | null`（都在 `usage.js`）
- `statusSegments` 的第一個參數多收 `rateLimits`、`cost`；新欄位的 key 是 `quota5h`、`quota7d`、`cost`

- [ ] **Step 1: 寫會失敗的測試**

```ts
expect([3,120,NaN,undefined].map(percentLeft)).toEqual([97,0,null,null]);
expect([41,40,21,20].map(quotaTone)).toEqual(['success','warning','warning','danger']);
expect([{usd:5.849},{usd:5.849,hasUnknownPrice:true},{usd:0},null].map(formatCost)).toEqual(['~$5.85','~$5.85?',null,null]);
const row = facts => segmentsText(statusSegments({...empty,...facts},{hint:false}));
expect(row({percent:12,rateLimits:[{kind:'seven_day',percentUsed:10},{kind:'five_hour',percentUsed:3}],cost:{usd:5}})).toBe('ctx 12% | 5h left 97% | 7d left 90%');
expect(row({rateLimits:[{kind:'spend_limit',percentUsed:10}],cost:{usd:5.849}})).toBe('~$5.85');
```

  4 行既有斷言改成 `剩餘 89%`、`剩餘 76%`。另加一個第二頁測試：`hasUnknownPrice` 時花費列含 `含價格未知的模型`。
- [ ] **Step 2:** 跑測試，預期失敗。
- [ ] **Step 3:** 實作，並在 Task 2 的 `blocks.fields` 補上三個新欄位的顏色。
- [ ] **Step 4:** 跑測試，預期通過。
- [ ] **Step 5:** Commit：`feat(attention-mod): show quota left or estimated cost in the folded row`

### Task 4: 設定與套色

**Files:**
- Modify: `.claude-plugin/plugin.json`（四個 `userConfig`，都有 `type`、`title`、`description`、`options`、`default`）, `hooks/register.js`, `tests/fixtures.ts`
- Test: `tests/panel.test.ts`

**Interfaces:**
- Consumes: Task 2 的 `settingsFrom`、`resolveBackground`、`activeTheme`、`toneColor`、`styleRow`
- Produces: `themeFor(placement) -> Theme`（`register.js`；`'dock'` 用 `dock` 的深淺版，其他用 `background`）；fixture 選項 `configRows`、`configSet`，記錄在 `record.configSets`

- [ ] **Step 1: 寫會失敗的測試**（設定用 `test` 的 `TestOptions` 帶入）：
  - `darkTheme:'暖流'`、Claude Code 主題 `dark-ansi`：dock 摘要框線是 `#ff8c00`、外部輸入是 `#ffffff`，有等待時即時框線仍是 `yellow`。
  - 同一設定、主題改成 `light`：摘要框線回到 `cyan`（因為 `lightTheme` 是 `預設`）。
  - `background:'淺色'`、`lightTheme:'暖流'`、主題 `dark-ansi`：dock 摘要框線是 `#ff8c00`、外部輸入是 `#ffffff`；收起行的 model 底色是 `#ffe0b0`；inline 的摘要欄位名是 `#b24a00`。
  - `$.config.list()` 丟例外：沿用上次的背景，面板照常畫。
  - 收起後，狀態列、窄視窗收起畫面與 `$.ui.status` 純文字都含 `‹‹‹`，不含 ` | `。
- [ ] **Step 2:** 跑測試，預期失敗。
- [ ] **Step 3:** 實作。`register` 讀設定；`refreshSession` 加讀 `theme`，`session.start` 時也讀一次。繪圖函式多收 `theme` 參數，`colorFor(x)` 改成 `toneColor(theme, x)`。`drawFoldedRow` 改由 `styleRow` 產生 `Text`。
- [ ] **Step 4:** 跑測試與 `claude plugin validate --strict .`，預期都通過。
- [ ] **Step 5:** Commit：`feat(attention-mod): choose a theme for dark and light backgrounds`

### Task 5: 重載後保留畫面

**Files:**
- Create: `hooks/ui-state.js`, `types/index.d.ts`
- Modify: `.claude-plugin/plugin.json`（`"types": "./types/index.d.ts"`）, `hooks/register.js`
- Test: `tests/ui-state.test.ts`, `tests/lifecycle.test.ts`

**Interfaces — Produces:**
- `INITIAL_UI = {parked:false, closed:false, collapsed:false, page:1}`
- `uiFrom(raw) -> typeof INITIAL_UI`；逐欄檢查型別，`page` 只收 1 到 4
- `saveUi($)`；狀態存在 `{plugin:'attention-mod', key:'ui'}`

- [ ] **Step 1: 寫會失敗的測試**

```ts
expect(uiFrom(undefined)).toEqual(INITIAL_UI);
expect(uiFrom({parked:'yes',page:9,collapsed:true})).toEqual({...INITIAL_UI,collapsed:true});
```

  生命週期測試，先在 `$.state` 放好值再觸發 `session.start`：
  - `parked:true`：沒有 `ui.open`，不必等五個 tick 就在狀態列畫出含 model 的收起行，並清掉一次 `$.ui.status`。
  - `closed:true`：沒有 `ui.open`。
  - `page:2`：打開後在第二頁。
  - 讀取丟例外：照初始狀態打開面板。
  - 按「收起面板」後，`$.state` 的 `parked` 是 `true`。
- [ ] **Step 2:** 跑測試，預期失敗。
- [ ] **Step 3:** 實作。`session.start` 依序還原畫面、讀 Claude Code 主題、決定是否 `ui.open`；還原成 `parked` 時立刻呼叫 `refreshSession($)`。四個值每次改變後都呼叫 `saveUi($)`，失敗不影響操作。
- [ ] **Step 4:** 跑測試與 `validate --strict`，預期都通過。
- [ ] **Step 5:** Commit：`feat(attention-mod): keep the panel's view across a reload`

### Task 6: Theme 分頁

**Files:**
- Create: `hooks/preview.js`
- Modify: `hooks/register.js`（`PAGE_TABS`、`setPage`、指令說明、頁面分流）, `hooks/view.js`（`pageFromArgs`、`PAGE_SECTIONS`）
- Test: `tests/preview.test.ts`, `tests/panel.test.ts`, `tests/view.test.ts`, `tests/notes-panel.test.ts`

**Interfaces:**
- Consumes: `buildTheme`、`THEME_NAMES`、`styleRow`、`statusSegments`、`saveUi`、Task 1 記錄的設定 key
- Produces: `previewModel(facts, settings, {background, reason}) -> {heading, applyLabel, field:'darkTheme'|'lightTheme', themes:[{name, active, runs, accent, input}]}`；`applyTheme($, field, name)`

- [ ] **Step 1: 寫會失敗的測試**
  - `previewModel`：深色時 `field` 是 `darkTheme`、`applyLabel` 是 `套用到深色`；淺色對應 `lightTheme`、`套用到淺色`；`runs` 只含目錄、branch、context；只有目前的 theme `active`；`heading` 是 `目前背景：深色（依 Claude Code 主題 dark-ansi）`。
  - 分頁列依序是 `即時`、`更多`、`Theme`，沒有 Quick Notes。`/attention 3` 開 Theme，`/attention 4` 開 Quick Notes，`pageFromArgs('5')` 是 null。
  - Theme 頁在 dock 與 inline 都列出兩個 theme。使用中的 theme 顯示 `● 使用中`，沒有套用按鈕。最後一行是 `背景與分隔符號請到 /config 修改`。
  - 從第四頁切到別頁時，尚未寫入的筆記會存檔；套用前也會先存。
  - 既有測試配合換頁碼：`notes-panel.test.ts` 的 `/attention 3` 改成 `4`，`panel.test.ts:308` 的說明改成 `/attention 1–4 切頁`；`panel.test.ts:317,319,380` 與 `notes-panel.test.ts:125` 的分頁名稱加上 `Theme`。
  - 按「套用到深色」：`record.configSets` 剛好一筆，欄位是 `darkTheme`、值是 `暖流`。
  - 第一次寫入未完成時再按一次：仍然只有一筆。
  - 回傳 `{deny:'鎖\u001b[31m定'}`：面板顯示原因、不含 ESC，theme 不變。
  - 寫入丟例外：顯示 `無法寫入設定`。
- [ ] **Step 2:** 跑測試，預期失敗。
- [ ] **Step 3:** 實作。`applyTheme` 先等 `saveUi($)` 與 `persistNotes($, true)` 完成再呼叫 `$.config.set`，因為寫入後 mod 會重載。原本判斷 `page === 3` 的 Quick Notes 分支都改成第四頁。
- [ ] **Step 4:** 跑測試與 `validate --strict`，預期都通過。calls inventory 新增的只有 `config.list`、`config.set`、`state.set`，以及 `state.get` 的本 mod key。
- [ ] **Step 5:** Commit：`feat(attention-mod): add a Theme page that previews and applies themes`

### Task 7: 文件、版本與實機確認

**Files:**
- Modify: `.claude-plugin/plugin.json`, `hooks/meta.js`, `README.md`, `docs/runtime-api.md`, `docs/prototype-results.md`, `.claude/CLAUDE.md`, spec 列出的三份舊文件
- Create: `docs/decisions/2026-12-24-themes-and-config-writes.md`

- [ ] **Step 1:** 版本兩處改成 `0.8.0`。
- [ ] **Step 2:** 照 spec「連帶修改」與「取代的舊決定」更新文件。README 要寫：四個設定、Auto 主題判斷不出深淺時怎麼改、改設定會重載並重置 token 累計與回饋草稿、花費是估計值。README 與 CLAUDE.md 裡「重載後回到展開」的說法一併改掉。
- [ ] **Step 3:** `grep -rn "已用\|重載外掛才\|不由 mod" README.md .claude docs hooks`，確認剩下的都是有加註的歷史紀錄。
- [ ] **Step 4:** 跑測試與 `validate --strict`，預期 0 fail。
- [ ] **Step 5:** 請 Tom 用 `claude --plugin-dir "$PWD"` 看深色與淺色各一次，並依序試 Theme 頁、套用、收起後從 `/config` 換 theme。截圖後放進 README。
- [ ] **Step 6:** Commit：`docs(attention-mod): document themes and release 0.8.0`

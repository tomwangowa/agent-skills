# team-task 次數上限 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 每件任務自動辯論最多 2 次、審查最多 4 輪，沒有未解決的重大問題就停；用完後，使用者每同意一次就加一次。

**Architecture:** 上限存進 `state.json`，已完成的輪數從 `hashes` 裡的結果檔推算。下一次呼叫的名稱、停止條件與報告都由這兩項決定，取代寫死的第 1、2 輪。

**Tech Stack:** Python 3 標準函式庫、`unittest`、假的 `codex` 與 `omp`。

**Spec:** `docs/superpowers/specs/2026-12-29-team-task-limits-design.md`

## Global Constraints

- 自動上限：`{"debate": 2, "review": 4}`，只定義一次。缺少 `limits` 的舊紀錄是 `{"debate": 1, "review": 2}`。
- 提案仍是 Codex 1 次、omp 1 次。新任務最多 8 次外部呼叫，舊任務 5 次。
- 重大問題是 `blocker` 與 `major`。
- 呼叫名稱：`debate`、`debate-2`、`review-1`、`review-2`……；結果檔是同名的 `.json`。
- 測試只用假的 agent，不得產生外部呼叫，也不得碰使用者進行中的任務。
- 程式註解與輸出用英文；`SKILL.md`、任務單與報告用繁體中文。
- 新增的文件不寫 home 完整路徑，也不寫工作專案的名稱。
- **不逐項 commit。** 全部完成並審查後，取得使用者同意，才做一個 commit。

## Review Focus

1. 舊版已把 `review-2` 交給 subagent，更新後才 `submit`：應照常完成（Task 2）。
2. 舊任務加跑辯論，但沒有第一次辯論的計畫副本：應能送出，只是不附前一版計畫（Task 5）。
3. 審查通過後只改計畫、沒改程式碼：重新核准後可以再審（Task 3）。
4. 審查通過後改壞程式碼、測試失敗：不送審，但仍能出報告和結案（Task 3）。
5. 加跑到第 10 輪以上：輪數要讀完整數字，不能只看最後一個字元（Task 1）。

## 檔案

| 檔案 | 負責什麼 |
| --- | --- |
| `team-task/scripts/team_task.py` | 所有流程改動 |
| `team-task/prompts/debate.md`、`code-followup.md`（由 `code-round2.md` 改名） | 後續輪次的指示 |
| `tests/test_team_task_state.py`、`tests/test_team_task_flow.py` | 狀態與流程測試 |
| `team-task/SKILL.md`、`CLAUDE.md`、`README.md`、`README.zh.md`、`RELEASE_NOTES.md` | 說明 |
| `plugin-packages.json`、`tests/test_plugin_packages.py`、`plugins/` | 版號與產出的套件 |

---

### Task 0: 工作環境與基準

- [ ] **Step 1:** `git fetch origin`，再執行 `git worktree add --no-track -b feat/team-task-limits ../agent-skills-team-task-limits origin/main`。把規格與本計畫**移過去**（留在主資料夾會擋住合併後的 `git pull`），之後都在該資料夾工作。
- [ ] **Step 2:** 依 `.github/workflows/tests-and-plugin-integrity.yml` 的工作目錄執行 `npm ci`，再執行 `python3 -m unittest discover -s tests`、`python3 scripts/build_plugins.py --check`、`python3 scripts/validate_skills_catalog.py` 與 `npm test`，記下結果。原本就有的失敗先回報使用者，不算到這次改動。

### Task 1: 上限、輪數與任務單

**Files:** Modify `team_task.py`；Test `tests/test_team_task_state.py`

**Interfaces（後面的工作都會用到）:**

```python
LIMITS = {'debate': 2, 'review': 4}
OLD_LIMITS = {'debate': 1, 'review': 2}
def limits_of(state: dict) -> dict[str, int]          # what the user approved in the brief
def allowed_rounds(state: dict, kind: str) -> int     # limits_of + state.get('extra', {})
def call_name(kind: str, number: int) -> str          # ('debate', 1) -> 'debate'
def parse_call(name: str) -> tuple[str, int]          # 'review-10' -> ('review', 10)
def rounds_done(state: dict, kind: str) -> int        # saved results found in state['hashes']
def next_call(state: dict) -> str | None              # by stage; None when no call can follow
def save_output(record, name, value, **changes)       # result, hash and state changes in one save
def render_brief(brief, agents, limits, outgoing=False) -> str
```

- [ ] **Step 1: 寫測試**

```python
class LimitTests(RepoCase):
    def test_new_task_stores_the_limits_and_the_brief_names_them(self):
        text = (self.start() / 'brief.md').read_text(encoding='utf-8')
        self.assertEqual(self.state()['limits'], {'debate': 2, 'review': 4})
        self.assertEqual(self.state()['extra'], {})
        for words in ('最多 7 次', '辯論最多 2 次', '審查最多 4 輪', '最多 8 次外部呼叫'):
            self.assertIn(words, text)

    def test_record_without_limits_keeps_the_old_ones(self):
        import team_task
        self.assertEqual(team_task.limits_of({}), {'debate': 1, 'review': 2})
        self.assertEqual(team_task.allowed_rounds({'extra': {'review': 1}}, 'review'), 3)
        text = team_task.render_brief(BRIEF, {'codex': 'cli', 'omp': 'cli'}, team_task.limits_of({}), outgoing=True)
        self.assertIn('最多 4 次', text)
        self.assertIn('最多 5 次外部呼叫', text)

    def test_call_names_keep_every_digit(self):
        import team_task
        for name, call in (('debate', ('debate', 1)), ('debate-2', ('debate', 2)), ('review-10', ('review', 10))):
            self.assertEqual(team_task.parse_call(name), call)
            self.assertEqual(team_task.call_name(*call), name)
```

  `BRIEF` 從 `team_task_support` 匯入。`test_reserve_call_persists_before_spawn_and_refuses_repeats` 改成依序保留
  `propose`、`debate`、`debate-2`、`review-1` 到 `review-4`，再確認重複的 `review-4` 與超過上限的 `review-5` 都被拒絕。
- [ ] **Step 2:** `python3 -m unittest discover -s tests -p 'test_team_task_state.py'`，預期新測試失敗。
- [ ] **Step 3: 實作。** `cmd_start` 寫入 `limits` 與 `extra`。`reserve_call` 接受 `propose`、`propose-omp`，以及輪數不超過
  `allowed_rounds` 的名稱，取代 `CALL_STAGES`。`next_call` 取代 `PENDING`，`proposed`、`debating` 對應下一次辯論，
  `planned`、`responding`、`reviewed` 對應下一輪審查。`NEXT` 改由 `next_step(state)` 讀取，才能填入正確的 `response-N.json`。
  所有 `render_brief` 呼叫都傳 `limits_of(state)`。`cmd_status` 多印 `rounds: debate 1/2, review 0/4`。
- [ ] **Step 4:** 執行 `python3 -m unittest discover -s tests -p 'test_team_task_*.py'`，預期全部通過。

### Task 2: 多輪審查與未解決清單

**Files:** Modify `team_task.py`；`git mv` `code-round2.md` → `code-followup.md`；Modify `plugin-packages.json`；Test `tests/test_team_task_flow.py`

**Interfaces:**
- Consumes: Task 1 全部。
- Produces: `open_findings(record: Path, state: dict) -> list[dict]`，回傳到最後一輪為止仍未解決的重大問題，保留原編號。
- `check_response(record, number, severe)` 讀 `response-{number}.json`。
- 測試輔助：`ReviewCase.respond(*rows, number=1)`；`FlowCase.old_limits()` 從 `state.json` 刪除 `limits` 與 `extra`。

- [ ] **Step 1: 寫測試**（以下都在 `ReviewTests`；每輪之間用 `respond` 回覆）

```python
def test_unresolved_finding_without_a_new_one_is_not_a_pass(self):
    self.ready(review(finding()), review(prior=[('R1-1', 'unresolved')]), review(prior=[('R1-1', 'resolved')]))
    self.ok('review')
    self.respond(('R1-1', 'disputed', 'line 1'))   # the code stays as it is
    self.ok('review')
    self.assertEqual(self.state()['stage'], 'responding')
    self.assertIn('response-2.json', self.refused(2, 'review'))
    self.respond(('R1-1', 'fixed', 'x'), number=2)
    self.ok('review')
    self.assertEqual(self.state()['stage'], 'reviewed')
    self.assertIn('Remainder is lost', self.sent('codex', 5))

def test_review_stops_after_four_rounds(self):
    self.ready(review(finding()), *(review(finding(), prior=[(f'R{n}-1', 'resolved')]) for n in (1, 2, 3)))
    self.ok('review')
    for number in (1, 2, 3):
        self.respond((f'R{number}-1', 'fixed', 'x'), number=number)
        self.ok('review')
    self.assertEqual(self.state()['stage'], 'reviewed')
    self.refused(2, 'review')
    self.assertEqual(self.count('codex') + self.count('omp'), 7)

def test_retry_does_not_use_up_a_round(self):
    self.ready(review(finding()), {'exit': 1}, *(review(finding(), prior=[(f'R{n}-1', 'resolved')]) for n in (1, 2, 3)))
    self.ok('review')
    self.respond(('R1-1', 'fixed', 'x'))
    self.refused(5, 'review')
    self.ok('allow-retry', '--stage', 'review-2', '--quote', 'again')
    self.ok('review')
    for number in (2, 3):
        self.respond((f'R{number}-1', 'fixed', 'x'), number=number)
        self.ok('review')
    self.assertEqual(self.state()['stage'], 'reviewed')
    self.assertTrue((self.record() / 'review-4.json').exists())
```

  另外：
  - `test_third_round_is_refused` 改名為 `test_old_task_still_stops_after_two_rounds`，在 `ready` 之後呼叫 `old_limits()`，其餘斷言不變。
  - `test_each_call_gets_its_own_prompt_on_stdin` 的 `second and last round` 改成 `follow-up round`。
  - `SubagentTests.test_old_pending_review_can_still_be_submitted`：第二輪等待答案時刪除 `limits` 與 `extra`，再 `submit`，預期為 `reviewed`。
  - `SubagentTests.test_review_goes_on_to_a_third_round`：第二輪回答 `R1-1` 仍是 `unresolved`，預期為 `responding`；第三輪解決後為 `reviewed`，三輪使用三個不同資料夾。
- [ ] **Step 2:** 執行 `python3 -m unittest discover -s tests -p 'test_team_task_flow.py'`，確認新測試失敗的原因是輪數限制。
- [ ] **Step 3: 實作。** `cmd_review` 的輪數是 `rounds_done + 1`。第二輪起附上 `findings.json`、`response.json`、`previous-diff.patch`，
  使用 `code-followup`，並以 `require_prior` 核對未解決清單。`finish_review` 在清單不是空的而且還有輪數時進入 `responding`，否則為 `reviewed`；
  結果與階段用同一次 `save_output` 寫入。舊問題只有明確標為 `resolved` 才移出清單。`cmd_submit` 用 `parse_call` 判斷種類與輪數。
  輸出沿用 `round N: X blocker/major, Y minor`，後面加上 `, Z earlier still open`。
- [ ] **Step 4: 改提示詞。** `code-followup.md` 開頭改為 `You are an independent code reviewer in a follow-up round.`，並加上：
  `If material/findings.json is empty, the last round passed and the code or the plan changed afterwards: leave "prior" empty.`
- [ ] **Step 5:** 重跑 Step 2 的指令，預期全部通過。

### Task 3: 通過後又改了程式碼或計畫

**Files:** Modify `team_task.py`；Test `tests/test_team_task_flow.py`

**Interfaces:**
- Consumes: `open_findings`、`rounds_done`、`allowed_rounds`。
- Produces: `changed_since_review(record: Path, state: dict, brief: dict) -> bool`，供 Task 5 使用。
- 狀態新增 `reviewed_plan`，是最後一次審查所依據的計畫雜湊。

- [ ] **Step 1: 寫測試**

```python
def test_change_after_a_pass_gets_another_round(self):
    self.ready(review(), review())
    self.ok('review')
    self.assertIn('already reviewed', self.refused(2, 'review'))
    self.assertEqual(self.count('codex'), 3)
    self.write('app.py', 'print("LATER")\n')
    self.ok('review')
    self.assertIn('LATER', self.sent('codex', 4))
    self.ok('report')
    self.assertNotIn('app.py', self.report_part('需要你決定的事'))

def test_plan_changed_after_a_pass_can_be_approved_and_reviewed(self):
    self.ready(review(), review())
    self.ok('review')
    self.put('plan.md', 'NEW-PLAN')
    self.refused(2, 'review')
    self.ok('approve', 'plan', '--quote', 'ok')
    self.ok('review')
    self.assertIn('NEW-PLAN', self.sent('codex', 4))
    self.assertIn('Check the whole diff.patch', self.sent('codex', 4))

def test_failing_tests_after_a_pass_do_not_block_the_end(self):
    self.ready(review(), test_command='! grep -q BROKEN app.py')
    self.ok('review')
    self.write('app.py', 'BROKEN\n')
    self.refused(4, 'review')
    self.ok('report')
    self.assertIn('app.py', self.report_part('需要你決定的事'))
    self.ok('close', '--decision', 'stop')
```

  再加 `test_change_that_is_never_sent_needs_no_round`：通過後只新增 `pic.bin`（內容 `b'\xff\xfe'`），`review` 被拒絕且沒有新的呼叫，報告列出 `pic.bin`。
  `test_change_after_a_pass_gets_another_round` 另外確認第二輪沒有 `plan-changed.txt`；再加 `test_plan_changed_between_rounds_is_pointed_out`：第一輪有問題，改計畫並核准後送第二輪，材料要有這個檔案。
- [ ] **Step 2:** 執行流程測試，預期新測試失敗。
- [ ] **Step 3: 實作。** 在 `reviewed` 執行 `review` 時，於執行測試之前依序檢查：
  1. 計畫改過但還沒核准：要求 `approve plan`。
  2. `open_findings` 不是空的：表示已達上限，提示 `allow-more`。
  3. 目前 diff 與 `diff-{rounds_done}.patch` 相同，`hashes['plan']` 也與 `reviewed_plan` 相同：回覆 `this code and plan were already reviewed`。
  4. 已達上限：提示 `allow-more`。

  第二輪起，只要 `hashes['plan']` 與 `reviewed_plan` 不同（包含 `responding`），就附上 `material/plan-changed.txt`，內容為
  `The plan changed after the last round. Check the whole diff.patch against the new plan.md, not only what changed since the last round.`
  `code-followup.md` 也加上：`If material/plan-changed.txt exists, follow it: findings may then concern any part of the diff.`
  `finish_review` 儲存 `reviewed_plan`；讀取時若沒有這個欄位，視為 `hashes['plan']`。`approve plan` 接受 `reviewed`；
  舊紀錄沒有 `reviewed_plan` 時，先存入原本核准的雜湊，再更新。
- [ ] **Step 4:** 執行流程測試，預期全部通過。

### Task 4: 第二次辯論

**Files:** Modify `team_task.py`、`team-task/prompts/debate.md`；Test `tests/test_team_task_flow.py`

**Interfaces:**
- Produces: 階段 `debating`；送出時存下 `plan-debated-{n}.md`；測試常數 `DISAGREE = {'data': {'verdict': 'disagree', 'points': [{'topic': 'TOPIC-TAG', 'position': 'p', 'evidence': 'e'}]}}`。

- [ ] **Step 1: 寫測試**（放在 `PlanTests`）

```python
def test_agreement_ends_the_debate(self):
    self.to_proposed()
    self.ok('debate')
    self.assertEqual(self.state()['stage'], 'debated')
    self.refused(2, 'debate')

def test_disagreement_gets_one_more_debate_on_a_changed_plan(self):
    self.codex(proposal('CODEX-TAG'), DISAGREE, DISAGREE)
    self.to_proposed()
    self.ok('debate')
    self.assertEqual(self.state()['stage'], 'debating')
    self.refused(2, 'approve', 'plan', '--quote', 'go')
    self.assertIn('plan.md', self.refused(2, 'debate'))
    self.assertEqual(self.count('codex'), 2)
    self.put('plan.md', 'SECOND-PLAN')
    self.ok('debate')
    for words in ('SECOND-PLAN', 'PLAN-TAG', 'TOPIC-TAG'):
        self.assertIn(words, self.sent('codex', 3))
    self.assertEqual(self.state()['stage'], 'debated')
    self.assertTrue((self.record() / 'debate.json').exists() and (self.record() / 'debate-2.json').exists())
```

  再加兩個：`test_old_task_debates_once`（刪除 `limits` 與 `extra` 後，一次 `disagree` 就是 `debated`），以及
  `SubagentTests.test_second_debate_uses_a_new_folder`（同一流程用 `submit` 完成，兩次資料夾不同）。
- [ ] **Step 2:** 執行流程測試，預期新測試失敗。
- [ ] **Step 3: 實作。** `cmd_debate` 接受 `proposed`、`debating`。第二次起，`plan.md` 與上次的副本相同就拒絕；材料加上
  `previous-plan.md` 與 `previous-debate.json`。副本不存在時略過比較，也不附 `previous-plan.md`。
- [ ] **Step 4: 改提示詞。** `debate.md` 第一段的 `Challenge that plan once; there is no second reply.` 改為 `Challenge that plan.`，並加上：
  `If material/previous-debate.json exists, check each of its points against the new plan and say which are settled. The plan may keep its choice when it gives a sound reason.`
- [ ] **Step 5:** 執行流程測試，預期全部通過。

### Task 5: 使用者同意後加跑

**Files:** Modify `team_task.py`；Test `tests/test_team_task_flow.py`

**Interfaces:**
- Consumes: `open_findings`、`changed_since_review`、`debating`。
- Produces: `allow-more --kind {debate,review} --quote TEXT`；`cmd_allow_more(args) -> None`。

- [ ] **Step 1: 寫測試**（`MoreTests(ReviewCase)`；審查測試用 `old_limits()`，讓上限為 2 輪）

```python
def test_one_approval_gives_one_round(self):
    self.ready(review(finding()), review(prior=[('R1-1', 'unresolved')]), review(prior=[('R1-1', 'unresolved')]))
    self.old_limits()
    self.ok('review')
    self.respond(('R1-1', 'fixed', 'x'))
    self.ok('review')
    self.assertIn('allow-more', self.refused(2, 'review'))
    self.refused(2, 'allow-more', '--kind', 'review', '--quote', ' ')
    self.ok('allow-more', '--kind', 'review', '--quote', 'ONE-MORE')
    self.assertEqual((self.state()['stage'], self.state()['extra']), ('responding', {'review': 1}))
    self.refused(2, 'allow-more', '--kind', 'review', '--quote', 'again')
    self.respond(('R1-1', 'fixed', 'x'), number=2)
    self.ok('review')
    self.assertEqual(self.state()['stage'], 'reviewed')
    self.refused(2, 'review')
    self.assertIn('ONE-MORE', (self.record() / 'approval.md').read_text(encoding='utf-8'))
```

  其他測試：
  - `test_nothing_left_to_do_means_no_extra_round`：第一輪未通過、第二輪通過且沒有變動時，加跑被拒絕。之後改 `app.py`，同一指令成功，階段仍是 `reviewed`，`review` 可再跑一輪。
  - `test_extra_round_does_not_change_the_approved_brief`：加跑後，送給 Codex 的 `brief.md` 仍寫 `最多 4 次`。
  - `test_extra_debate_for_an_old_task`：舊上限、一次 `disagree`、刪除 `plan-debated-1.md`，加跑後能送出，材料沒有 `previous-plan.md`。
  - `test_extra_debate_needs_a_disagreement`：最後一次是 `agree` 時被拒絕。
  - `test_retry_and_more_point_to_each_other`：已達上限時，`allow-retry` 的訊息提到 `allow-more`；加跑那輪出錯後，`allow-more` 的訊息提到 `allow-retry`。
- [ ] **Step 2:** 執行流程測試，預期新測試因沒有 `allow-more` 而失敗。
- [ ] **Step 3: 實作。** 檢查順序：任務沒有中止或等待答案、階段符合（辯論為 `debated`，審查為 `reviewed`）、次數已用完、還有事情要處理。
  通過後寫入 `approval.md`、`extra[kind]` 加 1。辯論回到 `debating`；審查有未解決問題時回到 `responding`，否則留在 `reviewed`。
- [ ] **Step 4:** 執行流程測試，預期全部通過。

### Task 6: 報告

**Files:** Modify `team_task.py`；Test `tests/test_team_task_flow.py`

**Interfaces:** Consumes: `rounds_done`、`open_findings`、`reviewed_plan`、`extra`。五個 `##` 標題與順序不變。

- [ ] **Step 1: 寫測試**（放在 `ReportTests`，該類別改為繼承 `ReviewCase`）

| 測試 | 情境 | 預期 |
| --- | --- | --- |
| `test_report_follows_a_finding_to_the_round_that_settled_it` | `R1-1` 第二輪未解決、第三輪解決 | `已修正的重大問題` 有 `R1-1` 與 `第 3 輪`；`需要你決定的事` 沒有 `R1-1` |
| `test_report_counts_rounds_and_extra_ones` | 舊上限加跑一輪 | 開頭有 `辯論 1 次`、`審查 3 輪`、`你同意加跑 1 次` |
| `test_report_names_the_last_disagreement` | 兩次都 `disagree` 後核准計畫，審查通過 | `需要你決定的事` 有 `TOPIC-TAG` |
| `test_report_says_when_the_plan_is_newer_than_the_review` | 通過後改計畫並核准，沒有再審 | `需要你決定的事` 有 `最後一次審查後` 與 `計畫` |
| `test_report_says_why_a_later_round_stopped` | 通過後改程式碼，加審時 Codex `exit 1` | `需要你決定的事` 有 `流程中途停止` 與 `codex failed` |

- [ ] **Step 2:** 執行流程測試，預期這五個失敗。
- [ ] **Step 3: 實作。** 讀取所有完成的輪次；每個重大問題取最後一次 `prior` 的狀態，以及該輪之前對應的 `response-N.json`。
  `irregularities` 在 `stopped`、`pending` 或階段不是 `reviewed` 時，都視為審查沒有完成。`report_key` 加入 `extra`。
  最後一次辯論仍有分歧時，計畫核准後寫 `核准計畫時 Codex 仍有不同意見，請確認裁決已落實`，核准前寫 `Codex 仍不同意計畫`，兩者都列出主題。
- [ ] **Step 4:** 執行 `python3 -m unittest discover -s tests -p 'test_team_task_*.py'`，預期全部通過。

### Task 7: 說明、版號與完整驗證

**Files:** `team-task/SKILL.md`、`CLAUDE.md`、`README.md`、`README.zh.md`、`RELEASE_NOTES.md`、`plugin-packages.json`、`tests/test_plugin_packages.py`、`plugins/`

- [ ] **Step 1: 更新 `SKILL.md`。** description 改為最多辯論兩次、審查四輪。流程第 7、8、10 到 12 步依規格改寫，並寫明：
  - 審查通過後改了程式碼或計畫，**必須在 `report` 之前**再執行 `tt review`；報告之後才改的，審查後要重出報告。
  - 達到上限仍有重大問題時，先 `report` 並停下來，使用者同意前不要繼續修正。
  - `allow-more` 用在正常跑完後加一次；`allow-retry` 用在呼叫出錯或中斷。兩者都要使用者針對這件事說的原話。
  - 每一輪都開新的 subagent。
- [ ] **Step 2: 更新其他說明。** `CLAUDE.md` 與兩份 README 改成最多兩次辯論、四輪審查、8 次外部呼叫，並說明你同意的加跑與重試另計。
  README 的最低版本維持 0.3.0，並寫明新上限從 0.4.0 起適用；較舊版本最多 5 次。`RELEASE_NOTES.md` 中英文各加一筆 `[minor][core]`，寫明進行中的任務維持舊上限。
- [ ] **Step 3: 升版並產出。** 兩個 `quality-gates` 的 `0.3.2` 改為 `0.4.0`（`plugin-packages.json`、`tests/test_plugin_packages.py`），不要動到同為 0.3.2 的 `work-journal`。
  新檔先 `git add -N`，再執行 `python3 scripts/build_plugins.py --write`。用 `git diff --stat plugins/` 確認其他套件只有產出紀錄改變；若實際內容也變了，先判斷是否要升版。
- [ ] **Step 4: 找遺漏。** `git grep -nE "code-round2|debates the plan once|at most two rounds|at most 5|辯論計畫一次|最多兩輪|最多 5 次|只回應一次|沒有第三輪|second and last round|no second reply" -- . ':!RELEASE_NOTES.md' ':!docs/superpowers'`，預期只剩 README 說明舊版上限的句子。
- [ ] **Step 5: 用真正的舊紀錄確認能接續。** 在暫存 repo 中，用 `23e1612` 的舊腳本與測試用的假 agent 跑到 `proposed`，再換成新腳本跑完。
  預期辯論 1 次、審查最多 2 輪，送出的任務單寫 Codex 最多 4 次，並能結案。不要碰使用者的真實任務。
- [ ] **Step 6: 完整驗證。** 執行 `python3 -m unittest discover -s tests`、`python3 scripts/build_plugins.py --check`、`python3 scripts/check_plugin_release.py`、`python3 scripts/validate_skills_catalog.py`、`npm test` 與 `git diff --check`，預期全部通過；再對 `team-task` 執行 `skill-auditor`。
- [ ] **Step 7: 審查與交付。** 載入 `completion-gate` 判斷風險，先問使用者審查要在哪裡跑，再執行一次 `code-review-claude`。處理完後回報結果，取得同意才 commit；push 與開 PR 再另外取得同意。

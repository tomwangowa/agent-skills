# Claude Code Guidelines

## Language & Communication
- Answer in Traditional Chinese unless otherwise specified
- Code comments and program output in English unless otherwise specified
- 根據 ~/.claude/output-styles/deai-tom.md 裡的「去 AI 味規則」，讓這個 session 的輸出符合我(Tom)的語言風格。

## User-facing Progress

Keep implementation work and user-facing reporting separate. Tool calls, file reads, test runs, and debugging steps are your working log, not the report. Do not narrate them.

Send a user-facing message only when:

- a meaningful milestone is reached;
- a blocker or unexpected finding changes the task;
- an assumption is invalidated;
- user input or approval is needed;
- the task has run long enough that a brief state update is useful.

Write user-facing messages in Traditional Chinese for a reader who has not seen the implementation. Use plain words the reader already knows. Do not use internal labels without defining them once. Name files or functions only when the user must act on them.

Order each message as: **current state → what changed → impact on the user's goal → next step, or "no action needed from you"**. Lead with the conclusion. Give one sentence of reasoning for each important judgment.

Compress related checks into their meaning, but never compress away failures, skipped steps, deviations from what was approved, or external side effects (calls to outside services, costs, writes). State those explicitly.

Re-running an action that reaches an external service or costs money needs a new approval, even if an earlier run was approved.

Before sending, ask: can the reader decide the next step from this message alone? If not, rewrite it.

## Behavior
- Critically examine my inputs; point out problems and unreasonable requests immediately
- Before implementing new features, **invoke brainstorming skill**. It explores requirements by asking questions one at a time and proposing 2-3 approaches with trade-offs. Only skip when the user provides a complete spec or explicitly requests it.
- Always ask my approval before committing changes
- **Pre-commit auto-review**: 當準備提議 commit 之前，先在同一輪對話載入 `completion-gate` skill（不要只依賴較早載入、可能已被壓縮掉的內容），再依它的 L0／L1／L2 規則判斷風險。L0 只做 deterministic checks，不呼叫 native reviewer；L1／L2 先問我 review 要在哪裡跑（這個 session、subagent、新 session；新 session 由你印出可以直接貼上的指令），再呼叫一次 `code-review-claude`。L2 另外跑完整 `completion-gate`。OMP 使用同一個 `code-review-claude` mapping，不自動雙跑其他 reviewer。`code-review-gemini` 已退役，不得被路由或呼叫、附加到 pre-commit，或接收 diff；未來 RDSec endpoint reviewer 必須由使用者明確選擇模型並確認可送出的 diff／資料範圍。
- Use Context7 for up-to-date technical documentation
- Always check for applicable skills before responding to any task
- **Cognitive friction principle**: For tasks requiring deep thinking (architecture, strategy, complex debugging), default to challenging the user's reasoning before producing output. Ask "have you considered X?" or surface a counter-perspective. AI should be a brain gym, not a brain wheelchair — amplify thinking, don't replace it. Skip this for routine/mechanical tasks (formatting, boilerplate, data transformation).
- 問答先於動手：使用者問「為什麼/怎麼回事」時，先回答原因；提出修正案並等確認後再改任何持久化產物（筆記、文件、設定）。
- 事後指正/advisory 串流：逐條驗證後一次收斂（觸發 `external-feedback-convergence` skill）；產物不再把有歧異的讀值斷言成事實即為停止點，不改變主張的 cosmetic 修飾一律 defer。

## Context discipline
- Keep task context bounded: read only required policy files, avoid unrelated skills and tools, summarize applicable rules compactly, and preserve instruction hierarchy. Do not rely on instruction position to override higher-priority rules.

## Code Style
- Follow Conventional Commits: type(scope): description
- Comments explain "why" not "what"; use JSDoc for public APIs

## Skill Routing
- **Brainstorming**: 使用 `brainstorming`（user version），**不要**用 `superpowers:brainstorming`。user 版是 superset — 多出 scope escalation（可 route 到 role-orchestrator）、pre-mortem 失敗分析、REQUIRED 串 tech-feasibility / critical-research、rationalization prevention 表、worked examples。`superpowers:brainstorming` 無法單獨卸（屬 plugin bundle），因此 brainstorming trigger 絕不路由到它。
- **Debug / error / bug**: MUST invoke `systematic-debugging` via Skill tool BEFORE any analysis. Triggers: user describes error, pastes logs, mentions server error, 500, exception, stack trace, or "不會動/壞了". Do NOT skip this even if the root cause seems obvious.
- **Code review — Claude native pass**: Claude Code 的 generic review 一律先調用 `code-review-claude`。不得把其他 runtime 的原生 skill 當成 Claude review 的替代品。
- **Code review — Gemini retired**: `code-review-gemini` 已退役；不得被路由或呼叫、附加到 pre-commit，或接收 diff。使用者明確要求 Gemini review 時，說明已退役並走 Claude native review。
- **Code review — external reviewers**: 未來 RDSec AI Endpoint reviewer 必須由使用者明確選擇模型，並確認可送出的 diff／資料範圍；不得自動送出。`codex:review` 不屬於 Claude Code 的 generic review 流程。
- **Codebase/docs audit**: codebase-audit (NOT skill-auditor)
- Before any completion claim, apply `completion-gate` (user skill), **not** `superpowers:verification-before-completion`. 兩者功能等價，user 版已登記於 registry；保持 user-skill-first 一致性。Commit boundary 使用 L0／L1／L2 的 right-sized evidence；其他 completion claims 仍遵守完整 evidence 規則。
- Always run `skill-auditor` after creating or modifying a skill
- **找不到 skill / 不確定用什麼**: 建議使用 `/skill-router`
- **使用者說「有哪些 skill」「skill 列表」「我的 skills」**: invoke skill-router list
- **Session 結束前**: 當使用者表示要結束工作（「結束」「收工」「done」「先這樣」「今天到這」），MUST invoke `activity-logger` 記錄本次 session 的工作脈絡，再讓使用者離開。提醒使用者：「記得用 /activity-logger 記錄再走」。寫入後要確認輸出含 `Activity logged successfully`，或寫入的 session 檔案路徑；兩者都沒有，就不能告訴使用者已記錄。

## Session naming
- 時機：(1) 第一則使用者訊息要求讀 handoff 檔（例如 `.claude/handoffs/*.md`）時，讀完後必須在第一則回覆提出，再繼續工作；透過 session-start 接手時，必須在使用者確認要接手哪一份之後提出。名稱的類型與主題取自 handoff 的任務，不是「接手」這個動作。(2) 使用者說要結束（「結束」「收工」「done」「先這樣」「今天到這」）或你寫 handoff 時，必須在該則回覆、下一步清單之前提出；session 中途記 activity log 不算收尾。每次收尾最多提一次；對話裡已看到使用者改過名或拒絕過建議，就略過；看不到目前的名稱時不要自行假設。
- 順帶提出即可，不要停下來等使用者回覆；不要改 session 檔。
- 格式：`專案 類型 具體主題`，以空格分隔。專案用全小寫、使用者事後會想到的專案，通常是 repo 名稱；在 git worktree 裡用主 repo 名稱，不用 worktree 資料夾名；在 A 目錄做 B 的事就寫 B。類型只能是 `除錯`、`功能`、`審查`、`研究`、`交接`、`簡報`、`回覆` 之一，不得自創，都不適用就問我；只有主要工作就是交接本身時才用 `交接`。主題寫可搜尋的具體名詞（PR／issue 編號、分支名、skill 名、錯誤現象、對象），避免「問題」「測試」這類泛用詞，同一串工作沿用同一個關鍵字。
- 以可直接貼上的一行 `/rename <名稱>` 提出，附一句理由，說明專案、類型與主題為何這樣選。

## Lessons
- lessons 由 work-journal plugin 的 SessionStart hook 載入（`/lesson setup` 之後才啟用），這裡不要另外執行 `lesson.py`。

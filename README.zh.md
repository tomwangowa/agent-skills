# Claude Code Skills

[English](./README.md) | **繁體中文**

一套在實務工作中長出來的 Claude Code 技能集。

這些 skills 不是為了展示 AI 能做什麼，而是為了解決一個具體問題：**當你把越來越多工作交給 AI，如何確保產出的品質不會隨著信任的增加而下降？**

我的做法是把工程紀律嵌入 AI 工作流程本身——用結構化流程對抗 AI 和人類共有的認知盲點。具體來說：

- **結構化 Code Review**：任何模型在檢視自己的產出時都會過度合理化——所以 review 是 skill 觸發的明確步驟，不是口頭承諾。一般 review 依目前 runtime 選原生 reviewer：Claude Code 用 `code-review-claude`，Codex 用 `code-review-codex`。`code-review-gemini` 已退役，不會自動執行。
- **Falsification-first**：研究類 skills 要求先搜尋反面證據，再搜尋支持證據。這不是悲觀，而是對確認偏誤的系統性防禦。
- **Evidence before assertion**：在宣稱任何工作「完成」之前，必須先執行驗證命令並確認輸出。說「通過測試」的前提是真的跑過測試。

這些原則不需要你同意我的做法——它們是可以拆開使用的獨立模組。你可以只用 code review，只用 research，或只用 presentation generator。每個 skill 都是自足的。

---

## 安裝並開始使用 CLI plugins

### 在 macOS 安裝

[下載 macOS 試用版安裝包](https://github.com/tomwangowa/agent-skills/releases/download/installer-macos-trial-2026-11-14/agent-skills-installer-macos-trial-2026-11-14.zip)。這是供手動測試的 GitHub 預發布版本，這份 ZIP 尚未透過真實宿主完成安裝驗收；內容與 SHA-256 檔案校驗值見[發布說明](https://github.com/tomwangowa/agent-skills/releases/tag/installer-macos-trial-2026-11-14)。

1. 先確認已安裝 Claude Code CLI 或 Codex CLI。安裝器需要可執行的 Python 3.11 以上版本；若缺少，會依支援的既有工具提供安裝選項。
2. 解壓 ZIP，開啟 `install-macos.command`。
3. 選擇 Claude Code 或 Codex，再選套件；閱讀各步驟提示後，確認要進行的操作。

適用的套件預設會勾選。Superpowers 強烈建議用在開發工作，但屬於選用項目，預設不勾選。已安裝的套件會保留；畫面提供更新選項時，再另外選取。若要移除，選 `Remove packages`；清單中的套件預設都不勾選。

這份 ZIP 只含 macOS 安裝入口，沒有收錄 Windows 或 Linux 安裝入口。

### 直接從 Marketplace 安裝

如果不想使用安裝器，也可以透過 CLI 的 marketplace 安裝套件。先新增 marketplace 一次，再只執行需要的套件命令；每一條安裝命令會安裝一個套件。Windows 與 Linux 使用者可直接使用以下指令，不必下載 macOS ZIP；這兩個平台尚未完成原生安裝驗收。

**Claude Code**

```bash
claude plugin marketplace add tomwangowa/agent-skills --scope user
claude plugin install quality-gates@tomwangowa --scope user
claude plugin install technical-decisions@tomwangowa --scope user
claude plugin install repo-workflow@tomwangowa --scope user
claude plugin install content-tools@tomwangowa --scope user
claude plugin install work-journal@tomwangowa --scope user
claude plugin install session-preferences@tomwangowa --scope user
claude plugin install skill-toolbox@tomwangowa --scope user
claude plugin install handoff-mod@tomwangowa --scope user
claude plugin install attention-mod@tomwangowa --scope user
```

**Codex**

```bash
codex plugin marketplace add tomwangowa/agent-skills --ref main
codex plugin add quality-gates@tomwangowa
codex plugin add technical-decisions@tomwangowa
codex plugin add repo-workflow@tomwangowa
codex plugin add content-tools@tomwangowa
codex plugin add work-journal@tomwangowa
codex plugin add session-preferences@tomwangowa
codex plugin add skill-toolbox@tomwangowa
```

### 更新已安裝的套件

套件有新版時，已經裝過的人要自己更新。全新安裝不需要這一步。

**Claude Code**：第一行先更新 marketplace 清單，少了它，`plugin update` 會以為自己已經是最新版。第二行每個已安裝的套件各跑一次，`quality-gates` 換成套件名稱。跑完重新啟動 Claude Code。

```bash
claude plugin marketplace update tomwangowa
claude plugin update quality-gates@tomwangowa --scope user
```

這個 marketplace 預設不會自動更新；想自動更新，在 Claude Code 輸入 `/plugin`，到 Marketplaces 分頁選 `tomwangowa` 開啟。

**Codex**：下面這行會更新清單，也會把已安裝的套件換成新版（以 Codex CLI 0.173.0 搭配本機 git 來源確認過）。開新工作階段後生效。版本沒有變的話，再執行 `codex plugin add <套件名稱>@tomwangowa`。

```bash
codex plugin marketplace upgrade tomwangowa
```

套件用途見[套件清單](docs/plugins/README.md)；work-journal MCP 設定、hooks 檢視等細節見[安裝與設定指南](docs/plugins/installation.md)。

### 從工作開始

大多數情況直接用白話描述需求即可。若要指定某個 skill，Claude Code 使用 `/package:skill`，Codex 使用 `$package:skill`。[使用範例](docs/plugins/usage-examples-zh.md)列出常見工作情境、適合的套件，以及可以直接改寫的提示。

完整套件清單見 [Skills Catalog](SKILLS_CATALOG.md)；安裝器操作細節見[安裝器說明](installer/README.zh.md)。

### 驗收與歷程

plugin 驗收說明、逐項結果與安裝器歷程，請見[驗收說明](docs/validation/skill-plugins/README.md)、[驗收資料](docs/validation/skill-plugins/acceptance.json)和[安裝器歷程](docs/validation/plugin-installer/README.md)。

## Skills Catalog

完整、生成式的 inventory，以及 lifecycle／surface 政策，都在 [SKILLS_CATALOG.md](./SKILLS_CATALOG.md)。若想依需求取得推薦，請用 `skill-router`。

### 手動研讀程式碼

`understand-repo`、`understand-file`、`understand-function` 都需要手動呼叫。Claude Code 與 Codex 已停用自動呼叫；路由器推薦也不會直接啟動它們。

| 研讀範圍 | Claude Code | Codex |
|----------|-------------|-------|
| 整個 repository | `/understand-repo` | `$understand-repo` |
| 單一程式檔案 | `/understand-file` | `$understand-file` |
| 函式或方法 | `/understand-function` | `$understand-function` |

在指令後加上 repository 路徑、檔案路徑或函式名稱。例如，Claude Code 使用 `/understand-file path/to/models.py`，Codex 使用 `$understand-file path/to/models.py`。

### Skills 維護

`skills-catalog.json` 是已追蹤 top-level skills 的治理來源，`SKILLS_CATALOG.md` 由它產生。改 catalog 後，執行 `python3 scripts/validate_skills_catalog.py --write`；commit 前執行 `python3 scripts/validate_skills_catalog.py --check`，確認 catalog、router、兩份 README、sync excludes 與生成的 index 一致。

若只想預覽同步且不改任何檔案系統內容，執行 `bash skill-sync/scripts/sync.sh --dry-run`；要預覽 additive mode，再加 `--no-delete`。一般 sync 仍是互動式操作，也可能建立設定的 target directories。

### Core Skills

<!-- core-skills:start -->
- [brainstorming](./brainstorming/SKILL.md) — 動手前先探索變更。
- [code-review-claude](./code-review-claude/SKILL.md) — 預設 code review。
- [code-review-codex](./code-review-codex/SKILL.md) — Codex 專用 review 路徑。
- [completion-gate](./completion-gate/SKILL.md) — 宣稱完成前先驗證。
- [handoff](./handoff/SKILL.md) — 留下可接手的 session 交接。
- [role-orchestrator](./role-orchestrator/SKILL.md) — 協調 PM → RD 工作。
- [skill-router](./skill-router/SKILL.md) — 找到適合的 skill 或 workflow。
- [skill-sync](./skill-sync/SKILL.md) — 同步 skills 到其他 agent surface。Grok 不需要：它本來就會讀 `~/.claude/skills` 和已安裝的 Claude Code plugin，同步過去只會讓 skill 重複出現。
- [tech-research-pipeline](./tech-research-pipeline/SKILL.md) — 跑一條嚴謹的研究流程。
<!-- core-skills:end -->

### MCP Server

將 skills 的資料查詢能力結構化為 MCP 工具，讓 Claude Code 能直接查詢你的工作歷史。

| Server | 說明 |
|--------|------|
| [skills-query-server](./skills-query-server/) | 提供 7 個結構化查詢工具：活動查詢、全文搜尋、活動記錄、時間軸追蹤、TODO 提取、決策追溯、工作儀表板。整合 activity-logger、work-log-analyzer、qa-to-notes 的資料來源（活動紀錄 + QA 知識筆記），透過 MCP 協議讓 Claude 直接存取。 |

**快速設定：**

```bash
# From a standalone clone, configure the selected data directories first.
# Review the preview; repeat without --preview to create missing settings.
export AGENT_SKILLS_CONFIG_DIR="$HOME/.config/agent-skills"
PYTHONPATH="$HOME/.claude/skills/runtime" python3 -m agent_skills_runtime.setup \
  --activities "/absolute/activities" --notes "/absolute/notes" --preview
npm --prefix "$HOME/.claude/skills/skills-query-server" ci
npm --prefix "$HOME/.claude/skills/skills-query-server" run build
claude mcp add -s user skills-query -- node "$HOME/.claude/skills/skills-query-server/dist/index.js"
```

詳見 [skills-query-server/README.md](./skills-query-server/README.md)。

## 關於 Code Review 的分層設計

**任何模型在檢視自己產生的程式碼時，都傾向對既有結構過度合理化。** 所以這個 repo 把 review 切成一個獨立步驟——以 skill 觸發、有 adversarial checklist、有 assumptions 清單——而不是靠「Claude 檢查一下自己寫的」這種同步審視。

### 依 runtime 分流的原生 reviewer

- **Claude Code → `code-review-claude`**：Claude 原生 review，包含 syntax 驗證、adversarial 檢查與 assumptions 清單。
- **Codex → `code-review-codex`**：Codex 原生 review，同樣先列 findings，再做本機驗證。
- **`code-review-gemini`**：已退役，只保留遷移參考；router、workflow 與 pre-commit 都不會執行它。

> **pre-commit auto-review** 依目前 runtime 選原生 reviewer。未來 RDSec endpoint reviewer 必須由你明確選擇模型，並確認可送出的 diff／資料範圍，才會向外送出。

---

## 關於研究管線

當 AI 幫你做技術評估時，最常見的失敗模式不是分析能力不足，而是**未經驗證的假設被包裝成結論**。一個看起來很完整的可行性報告，可能建立在 3 個從未測試過的隱性假設之上——直到實作時才發現底層根本不通。

研究管線（`tech-research-pipeline`）就是為了解決這個問題。它把 8 個研究 skills 串接成一條完整的驗證流水線，每個階段的產出成為下一階段的輸入：

```
brainstorming → tech-feasibility → assumption-extractor → micro-poc-validator
    → GATE A → critical-research → narrative-auditor → research-cross-validator
    → GATE B → research-synthesis → 決策文件
```

其中兩個閘門是關鍵設計：

- **Gate A**（micro-poc 之後）：如果 BLOCKING 級假設被實證推翻，**整條管線停止**，不浪費時間在已經失敗的基礎上繼續研究。
- **Gate B**（cross-validation 之後）：檢查所有階段的發現是否收斂一致。如果關鍵主張在不同驗證策略下互相矛盾，標記為 DISPUTED 而非硬下結論。

這條管線的設計來自一次痛苦的教訓：在一個 ScraperAPI 遷移專案中，一份看似完整的可行性報告漏掉了一個隱性假設（nodriver 不支援 WSS 連線），結果在實作數週後才發現整個架構不可行。如果當時有跑管線，Phase 3 的 micro-PoC 會在 Day 1 的 5 分鐘內就抓到這個問題。

你不需要每次都跑完整管線。每個 skill 都可以單獨使用——只是當決策的代價夠高時，完整管線能幫你在投入實作之前就找到那些「你不知道你不知道」的假設。

---

## 關於多 AI 協作任務

同一個 AI 自己規劃、自己寫、自己審查，會看不到自己的盲點。`team-task` 讓一件任務多聽其他 AI 的意見，不必在工具之間手動複製內容：

| 角色 | 由誰擔任 | 做什麼 |
|------|---------|--------|
| 主導 | Claude Code | 執行任務，也是唯一修改檔案的 AI |
| 第二意見 | Codex | 提案、辯論計畫最多兩次、審查程式碼最多四輪 |
| 額外想法 | omp（可自選模型的命令列工具） | 提案一次 |
| 額外想法（你要求才加） | Grok | 提案一次 |

- **由你決定：** 你先核准任務單，上面列出會送出的資料、模型和呼叫次數；之後再核准計畫。每件任務最多 8 次外部呼叫，有 Grok 時最多 9 次，沒有重大問題就提早停；要加跑或重試，都要你同意。（`quality-gates` 0.4.0 之前的上限是 5 次。）它不會自動 commit。
- **你的資料：** 其他 AI 拿到的是掃描過秘密的專案副本，不含 `.env` 檔案和你排除的路徑。秘密掃描認不出個資和客戶資料，這類路徑要自己排除，也要先確認公司允許把程式碼送到這些服務。
- **缺少工具時：** 沒有安裝 Codex 或 omp，就由全新的 Claude subagent 代替，並寫在報告裡。Grok 沒有人代替：沒安裝、沒登入，或專案太大來不及回答時，任務照常進行，報告會寫明原因。

這個 skill 還在實驗階段，只有你輸入指令才會執行。請在任務自己的分支上輸入：

```text
/quality-gates:team-task <任務目的>
```

需要 `quality-gates` 0.3.0 以上，而且只有 Claude Code 能用。適合有多種做法，或牽涉邏輯、資安的修改；改錯字不需要用它。首次設定見[使用範例](docs/plugins/usage-examples-zh.md)。

---

## 關於無人看管的執行與 Git 總覽

`goal-preflight` 幫你準備一件任務，讓 Claude Code 在你離開時做完。它把需求整理成任務說明，寫一份會實際操作成品的完成檢查，先把每個動作試過一遍，最後給你一行 `/goal` 指令貼上。還在實驗階段，包含在 `quality-gates` 0.5.0 以上，只有 Claude Code 能用：

```text
/quality-gates:goal-preflight <要做或要修的東西>
```

`git-status-tui` 用一個面板顯示單一 repo，或一個資料夾底下所有 repo 的狀態。它只讀取，不會 fetch。包含在 `repo-workflow` 0.4.0 以上，需要 Git 和 Perl。在 Codex 輸入 `$git-status-tui`，在 Claude Code 輸入：

```text
/repo-workflow:git-status-tui
```

---

## 關於 Superpowers 插件 Skills

Superpowers 插件的 skills（writing-plans、executing-plans、systematic-debugging、TDD 等）從 [superpowers](https://github.com/obra/superpowers) 插件載入。啟用後以 `superpowers:skill-name` 格式出現（如 `superpowers:writing-plans`、`superpowers:systematic-debugging`），不需要本地副本或 symlink。

---

## Quick Start

### 前置需求

- [Claude Code CLI](https://docs.anthropic.com/en/docs/claude-code)
- Python 3（獨立安裝的 hooks 和工作日誌腳本需要）；[Node.js](https://nodejs.org/)（工作日誌的 MCP server 需要）
- Git

### 安裝

**選項 1：直接 clone 到 skills 目錄（推薦）**

```bash
git clone https://github.com/tomwangowa/agent-skills.git ~/.claude/skills
```

**選項 2：Symlink 已有的 clone**

```bash
ln -s /path/to/cloned/repo ~/.claude/skills
```

### 設定 Slash Commands

Slash commands 放在 `~/.claude/commands/`，跟 skills 是不同目錄。主安裝完成後，把 repo 內附的 commands symlink 過去：

```bash
mkdir -p ~/.claude/commands
ln -s ~/.claude/skills/commands/sos.md ~/.claude/commands/sos.md
```

少了這一步，在 Claude Code 打 `/sos` 會出現「command not found」——即使背後的 `claude-workflow-designer` skill 已經裝好。

### 設定 Gemini CLI（選配）

任何 code review 流程都不會用 Gemini CLI：`code-review-gemini` 已退役。其他不相關的選配 skill 可能仍會使用它；除非那些 skill 提示需要，否則可跳過本節。

```bash
# 安裝 Gemini CLI
npm install -g @google/gemini-cli

# 設定 API key（從 https://aistudio.google.com/app/apikey 取得）
export GEMINI_API_KEY="your-api-key-here"

# 寫入 shell profile 使其永久生效
echo 'export GEMINI_API_KEY="your-api-key-here"' >> ~/.zshrc  # 或 ~/.bashrc
```

### 驗證安裝

```bash
# 確認 Claude Code 能看到 skills
ls ~/.claude/skills/

# 測試 Gemini CLI（僅當你安裝了 Gemini 相關 skills）
gemini "Hello, test"
```

---

## 使用範例

### Code Review（依目前 runtime）

```bash
# 1. Stage 你的改動
git add src/app.js

# 2. 在 Claude Code 中用自然語言觸發
> review the staged files
> 幫我 review 一下
> check code quality before commit
```

預設會在 Claude Code 觸發 `code-review-claude`，在 Codex 觸發 `code-review-codex`，產出包含以下面向的結構化報告：
- 🔴 High / 🟡 Medium / 🟢 Low 優先級 findings
- 語言別 checklist（Python / Shell / JS / TS / Java / PHP）命中
- **Adversarial quick check**：Assumption exposed / Mirror test / Suppression / What breaks this?
- **Assumptions Identified**：未驗證的契約清單
- **Refactored Patch**（選配；Claude Code 在受審內容不超過約 200 行或 3 個檔案時自動產出）

`code-review-gemini` 已退役。未來若要用 RDSec endpoint reviewer，必須先選擇模型，並確認送出的 diff／資料範圍。

### Activity Logger

```bash
# 首次使用：替換資料路徑，確認預覽後以相同參數移除 --preview 執行一次。
export AGENT_SKILLS_CONFIG_DIR="$HOME/.config/agent-skills"
PYTHONPATH="$HOME/.claude/skills/runtime" python3 -m agent_skills_runtime.setup \
  --activities "/absolute/activities" --notes "/absolute/notes" --preview

# 共用設定建立後，初始化選定的活動目錄。
~/.claude/skills/activity-logger/scripts/init_activities.sh init

# 透過 Claude Code 記錄
> log this activity
> record what I just did

# 或直接使用 CLI
~/.claude/skills/activity-logger/scripts/log_activity.sh \
  -d "Implemented user authentication" \
  -t task_completed \
  -c "Added OAuth2 support" \
  --tags "security,auth"

# 管理活動紀錄
~/.claude/skills/activity-logger/scripts/init_activities.sh info    # 查看 session 資訊
~/.claude/skills/activity-logger/scripts/init_activities.sh list    # 列出所有紀錄
~/.claude/skills/activity-logger/scripts/init_activities.sh stats   # 依類型統計
~/.claude/skills/activity-logger/scripts/init_activities.sh archive 30  # 歸檔 30 天前的紀錄
```

**活動類型**：`task_completed`、`bug_fixed`、`refactoring`、`research`、`documentation`、`review`

**紀錄位置**：外部 `work-journal.json` 的 `sources.activities`（進行中），其下的 `processed/`（已歸檔）。`CLAUDE_ACTIVITIES_DIR` 可明確覆寫活動路徑；相對路徑從設定根目錄解析。Shell 與 MCP 須使用相同環境。Setup 保留既有設定，不搬移舊紀錄。

Activity records 可與 `work-log-analyzer` 搭配使用，跨專案和 session 聚合分析。

---

## 各 Skill 依賴

| Skill | 依賴 |
|-------|------|
| code-review-gemini | 已退役的遷移參考，不是支援中的 review 路徑 |
| code-review-claude | 無外部依賴 |
| team-task | macOS 或 Linux 上的 Claude Code、Git、Python 3，以及 gitleaks 8.27.0+ 或 trufflehog 3.97.5+；建議安裝 Codex CLI 和 omp，Grok CLI 可裝可不裝 |
| goal-preflight | Claude Code、Git、Python 3；選用的外部檢查需要 Codex CLI 或 Grok CLI，以及和 team-task 相同的掃描工具 |
| git-status-tui | Git、Perl |
| secure-ai-development-gate | gitleaks 8.27.0+（建議；掃描歷史需要 Git 2.31+）或 trufflehog 3.97.5+；兩者都沒有時，只檢查常見樣式 |
| raise-the-bar | Python 3 和評審用的 CLI（Codex、omp 或 Claude Code）；送出的內容用同樣的工具掃描 |
| code-story-teller | Git |
| pr-review-assistant | [GitHub CLI](https://cli.github.com/)、Git |
| ui-design-analyzer | 無外部依賴（使用 Claude 原生多模態能力） |
| interactive-presentation-generator | 無外部依賴（內建 20 種樣式模板） |
| activity-logger | Python 3、`jq`、Git、bundled runtime 與外部 journal 設定 |
| lesson | Python 3（只用標準函式庫）、Git |
| work-log-analyzer | Python 3、`jq`、`date`、bundled runtime 與外部 journal 設定 |
| skill-auditor | bash 3.2+、awk（語意審查由當前代理人進行） |
| newsletter-digest | Python 3（內建 `parse_emls.py` 腳本） |
| skills-query-server | Node.js；來源編譯需要 lockfile 依賴與 TypeScript，測試工具版本見 server README |
| pptx-to-md | Python 3 + `uv` 或 `pip`（markitdown；`uvx` 可免安裝直接執行） |
| repo-sync | Git |
| skill-sync | `rsync`（macOS/Linux 預裝） |
| md-translate | 無外部依賴 |
| 其餘 skills | 無外部依賴 |

---

## 建立新 Skill

```bash
# 1. 建立目錄
mkdir my-skill

# 2. 建立 SKILL.md
cat > my-skill/SKILL.md << 'EOF'
---
name: My Skill Name
description: Brief description of when to use this skill.
---

# My Skill Name

## Instructions
Describe when and how Claude should use this skill.

## Examples
Provide example trigger phrases and expected behavior.
EOF

# 3.（選用）加入輔助腳本
mkdir my-skill/scripts

# 4. 用 skill-auditor 驗證品質
> audit my-skill
```

Audit 完成後，逐項檢視 findings：修正問題，或留下明確的 disposition；必要時重新 audit。完成審查後才打包乾淨的 runtime skill。Audit report 與其他驗證 artifact 屬於開發紀錄，除非 skill 在執行時明確需要，否則不要放進 production skill。

### Skill 目錄結構

```
skill-name/
├── SKILL.md           # 必要：skill 定義與指令
├── references/        # 選用：按需載入的 runtime 指引
├── scripts/           # 選用：輔助 shell 腳本
│   └── my_script.sh
└── other_files/       # 選用：僅限 runtime 需要的資源
```

---

## 疑難排解

| 錯誤訊息 | 可能原因 | 快速修復 |
|----------|---------|---------|
| `command not found: gemini` | Gemini CLI 未安裝 | `npm install -g @google/gemini-cli` |
| `GEMINI_API_KEY not set` | API key 未設定 | `export GEMINI_API_KEY="..."` |
| `this gitleaks does not report the files it skips` | gitleaks 低於 8.27.0 | `brew upgrade gitleaks` |
| `No staged changes` | 沒有 staged 的檔案 | `git add <files>` |
| `permission denied` | 腳本沒有執行權限 | `chmod +x *.sh` |
| `429 Resource exhausted` | API 配額用盡 | 等待重置或升級方案 |
| `401 Unauthorized` | API key 無效 | 重新產生 key |

---

## 更多文件

- **[SKILLS_ROADMAP.md](./SKILLS_ROADMAP.md)** — Skills 發展路線圖
- **[Cheatsheet (EN)](./cheatsheet/cheatsheet-en.md)** · **[速查表 (中文)](./cheatsheet/cheatsheet-zh.md)** — 快速參考

---

## License

MIT

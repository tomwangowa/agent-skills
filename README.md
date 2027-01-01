# Claude Code Skills

**English** | [繁體中文](./README.zh.md)

A collection of Claude Code skills grown out of real-world practice.

These skills aren't about showcasing what AI can do — they solve a specific problem: **as you delegate more work to AI, how do you ensure output quality doesn't degrade as trust increases?**

My approach is to embed engineering discipline into the AI workflow itself — using structured processes to counter cognitive blind spots shared by both AI and humans. Specifically:

- **Structured code review**: Any model over-rationalizes when reviewing its own output, so review is a skill-triggered step — not a verbal assurance. Generic review uses the active runtime's native reviewer: `code-review-claude` in Claude Code and `code-review-codex` in Codex. `code-review-gemini` is deprecated and never runs automatically.
- **Falsification-first**: Research skills require searching for counter-evidence before supporting evidence. This isn't pessimism — it's a systematic defense against confirmation bias.
- **Evidence before assertion**: Before claiming any work is "done", you must run verification commands and confirm the output. Saying "tests pass" requires actually running the tests.

These principles don't require you to agree with my approach — they're independent modules you can use separately. Pick just code review, just research, or just the presentation generator. Each skill is self-contained.

---

## Install and use the CLI plugins

### Install on macOS

[Download the macOS trial installer](https://github.com/tomwangowa/agent-skills/releases/download/installer-macos-trial-2026-11-14/agent-skills-installer-macos-trial-2026-11-14.zip). This GitHub pre-release is for manual testing; this exact ZIP has not yet been installed through a real host. See the [release notes](https://github.com/tomwangowa/agent-skills/releases/tag/installer-macos-trial-2026-11-14) for its contents and checksum.

1. Have Claude Code CLI or Codex CLI installed. The launcher needs a working Python 3.11+ interpreter; if it is missing, it can offer installation through an already-installed supported manager.
2. Extract the ZIP and open `install-macos.command`.
3. Choose Claude Code or Codex, select packages, review each prompt, and approve the changes you want.

Applicable packages are selected by default. Superpowers is strongly recommended for development work, but remains optional and unchecked by default. Existing installations stay in place; select an update only when the installer offers one. To uninstall, choose `Remove packages`; every package starts unchecked.

This ZIP contains the macOS installer only. Windows and Linux installers are not included.

### Install directly from a marketplace

If you prefer not to use the installer, install packages through your CLI marketplace. Add the marketplace once, then run only the commands for the packages you want; each install command installs one package. Windows and Linux users can use these commands without the macOS ZIP, but native installation on those platforms has not yet been verified.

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

### Update installed packages

Existing installations do not pick up a new package version by themselves. A new installation already gets the latest one.

**Claude Code**: the first line refreshes the marketplace list; without it, `plugin update` reports that you already have the latest version. Run the second line once for each installed package, replacing `quality-gates` with its name, then restart Claude Code.

```bash
claude plugin marketplace update tomwangowa
claude plugin update quality-gates@tomwangowa --scope user
```

This marketplace does not auto-update by default. To turn that on, run `/plugin` in Claude Code, open the Marketplaces tab and enable it for `tomwangowa`.

**Codex**: the command below refreshes the list and also moves installed packages to their new versions (checked with Codex CLI 0.173.0 against a local git source). Start a new session afterwards. If a version did not change, also run `codex plugin add <package>@tomwangowa`.

```bash
codex plugin marketplace upgrade tomwangowa
```

See the [package catalog](docs/plugins/README.md) for descriptions and the [installation guide](docs/plugins/installation.md) for details such as work-journal MCP setup and hook review.

### Start with a task

For most work, describe what you need in plain language. To call a specific skill directly, use `/package:skill` in Claude Code or `$package:skill` in Codex. The [usage examples](docs/plugins/usage-examples-en.md) show which package fits common tasks and give prompts you can adapt.

For the complete package inventory, see [Skills Catalog](SKILLS_CATALOG.md). For installer controls, see the [installer guide](installer/README.md).

### History and validation

For acceptance details, see the [validation guide](docs/validation/skill-plugins/README.md), [structured results](docs/validation/skill-plugins/acceptance.json), and [installer history](docs/validation/plugin-installer/README.md).

## Skills Catalog

The complete, generated inventory and its lifecycle/surface policy live in [SKILLS_CATALOG.md](./SKILLS_CATALOG.md). Use `skill-router` when you want a recommendation rather than a list.

### Manual Code Comprehension Skills

`understand-repo`, `understand-file`, and `understand-function` run only when explicitly invoked. Automatic invocation is disabled in both Claude Code and Codex; router recommendations do not invoke them.

| Scope | Claude Code | Codex |
|-------|-------------|-------|
| Repository | `/understand-repo` | `$understand-repo` |
| Source file | `/understand-file` | `$understand-file` |
| Function or method | `/understand-function` | `$understand-function` |

Include the repository path, file path, or function name after the command. For example: `/understand-file path/to/models.py` in Claude Code or `$understand-file path/to/models.py` in Codex.

### Skills Maintenance

`skills-catalog.json` is the governance source of truth for tracked top-level skills; `SKILLS_CATALOG.md` is generated from it. After changing the catalog, run `python3 scripts/validate_skills_catalog.py --write`; before committing, run `python3 scripts/validate_skills_catalog.py --check` to verify the catalog, router, both READMEs, sync excludes, and generated index agree.

For a sync preview that makes no filesystem changes, run `bash skill-sync/scripts/sync.sh --dry-run` (add `--no-delete` to preview additive mode). The regular sync command is interactive and may create configured target directories.

### Core Skills

<!-- core-skills:start -->
- [brainstorming](./brainstorming/SKILL.md) — explore a change before implementation.
- [code-review-claude](./code-review-claude/SKILL.md) — default code review.
- [code-review-codex](./code-review-codex/SKILL.md) — Codex-specific review path.
- [completion-gate](./completion-gate/SKILL.md) — verify before claiming completion.
- [handoff](./handoff/SKILL.md) — preserve a session handoff.
- [role-orchestrator](./role-orchestrator/SKILL.md) — coordinate PM → RD work.
- [skill-router](./skill-router/SKILL.md) — discover the right skill or workflow.
- [skill-sync](./skill-sync/SKILL.md) — sync skills to other agent surfaces. Not needed for Grok: it already reads `~/.claude/skills` and installed Claude Code plugins, so a sync would only show duplicates.
- [tech-research-pipeline](./tech-research-pipeline/SKILL.md) — run a rigorous research workflow.
<!-- core-skills:end -->

### MCP Server

Structures skill data query capabilities as MCP tools, letting Claude Code directly query your work history.

| Server | Description |
|--------|-------------|
| [skills-query-server](./skills-query-server/) | Provides 7 structured query tools: activity queries, full-text search, activity logging, timeline tracking, TODO extraction, decision tracing, and work dashboard. Integrates data from activity-logger, work-log-analyzer, and qa-to-notes (activity logs + QA knowledge notes) via MCP protocol for direct Claude access. |

**Quick setup:**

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

See [skills-query-server/README.md](./skills-query-server/README.md) for details.

## About the Layered Code Review Design

**Any model tends to over-rationalize existing structure when reviewing code it generated.** So this repo makes review an explicit, skill-triggered step — with an adversarial checklist and an assumptions list — instead of relying on "let Claude look it over."

### Native reviewers by runtime

- **Claude Code → `code-review-claude`** — Native Claude review with syntax verification, adversarial checks, and an assumptions list.
- **Codex → `code-review-codex`** — Native Codex review with the same local, findings-first discipline.
- **`code-review-gemini`** — Deprecated migration reference. Router, workflow, and pre-commit flows never invoke it.

> **Pre-commit auto-review** uses the native reviewer of the active runtime. Future RDSec endpoint reviewers require an explicit model choice and approval of the diff or data scope before anything is sent externally.

---

## About the Research Pipeline

When AI helps with technical evaluation, the most common failure mode isn't insufficient analysis — it's **unverified assumptions packaged as conclusions**. A seemingly thorough feasibility report might rest on 3 untested implicit assumptions — only discovered during implementation when the foundation doesn't hold.

The research pipeline (`tech-research-pipeline`) solves this problem. It chains 8 research skills into a complete verification pipeline, where each stage's output becomes the next stage's input:

```
brainstorming → tech-feasibility → assumption-extractor → micro-poc-validator
    → GATE A → critical-research → narrative-auditor → research-cross-validator
    → GATE B → research-synthesis → Decision Document
```

The two gates are key design elements:

- **Gate A** (after micro-poc): If a BLOCKING assumption is empirically disproven, **the entire pipeline stops** — no wasting time continuing research on a failed foundation.
- **Gate B** (after cross-validation): Checks whether findings from all stages converge consistently. If key claims contradict each other across verification strategies, they're marked DISPUTED rather than forced into a conclusion.

This pipeline's design came from a painful lesson: in a ScraperAPI migration project, a seemingly complete feasibility report missed an implicit assumption (nodriver doesn't support WSS connections), only discovered weeks into implementation when the entire architecture proved unviable. Had the pipeline been run, Phase 3's micro-PoC would have caught this in 5 minutes on Day 1.

You don't need to run the full pipeline every time. Each skill works independently — but when the cost of a decision is high enough, the full pipeline helps you find those "unknown unknowns" before committing to implementation.

---

## About Team Tasks

One AI that plans, writes and reviews its own work misses its own blind spots. `team-task` gets opinions from other AIs on one task, without copying text between tools by hand:

| Role | Who | What it does |
|------|-----|--------------|
| Lead | Claude Code | Runs the task and is the only one that edits files |
| Second opinion | Codex | Proposes, debates the plan at most twice, reviews the code for at most four rounds |
| Extra idea | omp, a command-line tool that lets you choose the model | Proposes once |
| Extra idea, only if you ask for it | Grok | Proposes once |

- **You decide.** You approve the brief, which lists the data to be sent, the models and the number of calls, and later the plan. A task makes at most 8 outside calls, or at most 9 with Grok, and stops early when nothing serious is left. More rounds and retries happen only when you agree. (Before `quality-gates` 0.4.0 the limit was 5 calls.) It never commits by itself.
- **Your data.** The other AIs get a copy of the project that was scanned for secrets, without `.env` files and the paths you exclude. A secret scan does not recognize personal or customer data, so exclude those paths yourself, and check that your company allows the code to go to these services.
- **Missing tools.** If Codex or omp is not installed, a new Claude subagent takes its place, and the report says so. Grok has no replacement: when it is not installed, not logged in or too slow, which can happen with a large project, the task goes on without it and the report says why.

It is experimental and runs only when you type it, on your task's own branch:

```text
/quality-gates:team-task <what you want done>
```

It needs the `quality-gates` package 0.3.0 or later and is available in Claude Code only. Use it for changes with several possible approaches, or changes that involve logic or security; it is not worth it for a typo. See the [usage guide](docs/plugins/usage-examples-en.md) for the first-time setup.

---

## About Unattended Runs and the Git Overview

`goal-preflight` prepares a task that Claude Code then finishes without you. It turns your request into a brief and a completion check that drives the real product, tries every operation first, and gives you a `/goal` line to paste. It is experimental, is part of `quality-gates` 0.5.0 or later, and works in Claude Code only:

```text
/quality-gates:goal-preflight <what to build or fix>
```

`git-status-tui` shows the state of one repository, or of every repository in a folder, in one panel. It only reads and never fetches. It is part of `repo-workflow` 0.4.0 or later and needs Git and Perl. In Codex, type `$git-status-tui`; in Claude Code:

```text
/repo-workflow:git-status-tui
```

---

## About Superpowers Plugin Skills

Superpowers plugin skills (writing-plans, executing-plans, systematic-debugging, TDD, etc.) are loaded from the [superpowers](https://github.com/obra/superpowers) plugin. They appear as `superpowers:skill-name` in your session (e.g., `superpowers:writing-plans`, `superpowers:systematic-debugging`). No local copies or symlinks needed.

---

## Quick Start

### Prerequisites

- [Claude Code CLI](https://docs.anthropic.com/en/docs/claude-code)
- Python 3 for standalone hooks and journal scripts; [Node.js](https://nodejs.org/) for the journal MCP server
- Git

### Installation

**Option 1: Clone directly to the skills directory (recommended)**

```bash
git clone https://github.com/tomwangowa/agent-skills.git ~/.claude/skills
```

**Option 2: Symlink an existing clone**

```bash
ln -s /path/to/cloned/repo ~/.claude/skills
```

### Set Up Slash Commands

Slash commands live in `~/.claude/commands/`, a separate directory from skills. After the main install, symlink the bundled commands into place:

```bash
mkdir -p ~/.claude/commands
ln -s ~/.claude/skills/commands/sos.md ~/.claude/commands/sos.md
```

Without this step, typing `/sos` in Claude Code returns "command not found" even though the backing `claude-workflow-designer` skill is installed.

### Set Up Gemini CLI (optional)

Gemini CLI is not used by any code-review flow: `code-review-gemini` is retired. Some unrelated opt-in skills may still use it; skip this section unless one of those skills asks for it.

```bash
# Install Gemini CLI
npm install -g @google/gemini-cli

# Set API key (get one from https://aistudio.google.com/app/apikey)
export GEMINI_API_KEY="your-api-key-here"

# Write to shell profile for persistence
echo 'export GEMINI_API_KEY="your-api-key-here"' >> ~/.zshrc  # or ~/.bashrc
```

### Verify Installation

```bash
# Confirm Claude Code can see the skills
ls ~/.claude/skills/

# Test Gemini CLI (only if you installed Gemini-powered skills)
gemini "Hello, test"
```

---

## Usage Examples

### Code Review (native to the active runtime)

```bash
# 1. Stage your changes
git add src/app.js

# 2. Trigger with natural language in Claude Code
> review the staged files
> check code quality before commit
```

The default trigger invokes `code-review-claude` in Claude Code or `code-review-codex` in Codex. Both return a structured report with:
- 🔴 High / 🟡 Medium / 🟢 Low priority findings
- Language-specific checklist hits (Python / Shell / JS / TS / Java / PHP)
- **Adversarial quick check** — Assumption exposed / Mirror test / Suppression / What breaks this?
- **Assumptions Identified** — unvalidated contracts the code relies on
- **Refactored Patch** (optional; Claude Code emits it when the reviewed content is ≤ ~200 lines or ≤ 3 files)

`code-review-gemini` is retired. A future RDSec endpoint reviewer will require you to choose the model and approve the exact diff or data scope first.

### Activity Logger

```bash
# First run: select data paths, review the preview, then repeat without --preview.
export AGENT_SKILLS_CONFIG_DIR="$HOME/.config/agent-skills"
PYTHONPATH="$HOME/.claude/skills/runtime" python3 -m agent_skills_runtime.setup \
  --activities "/absolute/activities" --notes "/absolute/notes" --preview

# Once shared settings exist, initialize the selected activity directory.
~/.claude/skills/activity-logger/scripts/init_activities.sh init

# Log via Claude Code
> log this activity
> record what I just did

# Or use CLI directly
~/.claude/skills/activity-logger/scripts/log_activity.sh \
  -d "Implemented user authentication" \
  -t task_completed \
  -c "Added OAuth2 support" \
  --tags "security,auth"

# Manage activity records
~/.claude/skills/activity-logger/scripts/init_activities.sh info    # View session info
~/.claude/skills/activity-logger/scripts/init_activities.sh list    # List all records
~/.claude/skills/activity-logger/scripts/init_activities.sh stats   # Stats by type
~/.claude/skills/activity-logger/scripts/init_activities.sh archive 30  # Archive records older than 30 days
```

**Activity types**: `task_completed`, `bug_fixed`, `refactoring`, `research`, `documentation`, `review`

**Record locations**: `sources.activities` in the external `work-journal.json` (active), with `processed/` underneath (archived). `CLAUDE_ACTIVITIES_DIR` explicitly overrides the activity path; relative paths resolve from the settings root. Use the same environment for shell and MCP. Existing settings are preserved; setup does not move old records.

Activity records can be used with `work-log-analyzer` for cross-project and cross-session aggregation analysis.

---

## Skill Dependencies

| Skill | Dependencies |
|-------|-------------|
| code-review-gemini | Deprecated migration reference; not a supported review path |
| code-review-claude | No external dependencies |
| team-task | Claude Code on macOS or Linux, Git, Python 3, and gitleaks 8.27.0+ or trufflehog 3.97.5+; Codex CLI and omp are recommended, Grok CLI is optional |
| goal-preflight | Claude Code, Git, Python 3; the optional outside check needs Codex CLI or Grok CLI and the same scanners as team-task |
| git-status-tui | Git, Perl |
| secure-ai-development-gate | gitleaks 8.27.0+ (recommended; Git 2.31+ for the history scan) or trufflehog 3.97.5+; with neither, only common patterns are checked |
| raise-the-bar | Python 3 and a judge CLI (Codex, omp or Claude Code); the same scanners check what is sent |
| code-story-teller | Git |
| pr-review-assistant | [GitHub CLI](https://cli.github.com/), Git |
| ui-design-analyzer | No external dependencies (uses Claude's native multimodal capabilities) |
| interactive-presentation-generator | No external dependencies (20 built-in theme templates) |
| activity-logger | Python 3, `jq`, Git, bundled runtime and external journal settings |
| lesson | Python 3 (standard library only), Git |
| work-log-analyzer | Python 3, `jq`, `date`, bundled runtime and external journal settings |
| skill-auditor | bash 3.2+, awk (semantic review by the active agent) |
| newsletter-digest | Python 3 (bundled `parse_emls.py` script) |
| skills-query-server | Node.js; source builds need lockfile dependencies and TypeScript (see server README for the supported test toolchain) |
| pptx-to-md | Python 3 + `uv` or `pip` (for markitdown; `uvx` runs ephemerally with no install) |
| repo-sync | Git |
| skill-sync | `rsync` (preinstalled on macOS/Linux) |
| md-translate | No external dependencies |
| All other skills | No external dependencies |

---

## Creating a New Skill

```bash
# 1. Create directory
mkdir my-skill

# 2. Create SKILL.md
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

# 3. (Optional) Add helper scripts
mkdir my-skill/scripts

# 4. Validate with skill-auditor
> audit my-skill
```

After the audit, review every finding, fix it or record an explicit disposition, and re-audit when needed. Package only the clean runtime skill after review. Audit reports and other validation artifacts are development records and should stay outside the production skill unless the skill explicitly needs them at runtime.

### Skill Directory Structure

```
skill-name/
├── SKILL.md           # Required: skill definition and instructions
├── references/        # Optional: on-demand runtime guidance
├── scripts/           # Optional: helper shell scripts
│   └── my_script.sh
└── other_files/       # Optional: runtime resources only
```

---

## Troubleshooting

| Error | Likely Cause | Quick Fix |
|-------|-------------|-----------|
| `command not found: gemini` | Gemini CLI not installed | `npm install -g @google/gemini-cli` |
| `GEMINI_API_KEY not set` | API key not configured | `export GEMINI_API_KEY="..."` |
| `this gitleaks does not report the files it skips` | gitleaks is older than 8.27.0 | `brew upgrade gitleaks` |
| `No staged changes` | No staged files | `git add <files>` |
| `permission denied` | Script lacks execute permission | `chmod +x *.sh` |
| `429 Resource exhausted` | API quota depleted | Wait for reset or upgrade plan |
| `401 Unauthorized` | Invalid API key | Regenerate key |

---

## More Documentation

- **[SKILLS_ROADMAP.md](./SKILLS_ROADMAP.md)** — Skills development roadmap
- **[Cheatsheet (EN)](./cheatsheet/cheatsheet-en.md)** · **[速查表 (中文)](./cheatsheet/cheatsheet-zh.md)** — Quick reference

---

## License

MIT

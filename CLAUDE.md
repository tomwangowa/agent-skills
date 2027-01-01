# CLAUDE.md

This file provides guidance to coding agents working in this repository. Claude Code reads `CLAUDE.md`; Codex reads `AGENTS.md`, which is a symlink to this file.

## Repository Overview

This is a Claude Code Skills repository containing custom skills that extend Claude Code's capabilities. Skills are user-defined prompts that can be triggered by specific phrases.

## Skill Structure

Each skill resides in its own directory with the following structure:
```
skill-name/
├── SKILL.md           # Skill definition (name, description, instructions)
└── scripts/           # Supporting scripts (optional)
```

### SKILL.md Format

The `SKILL.md` file uses YAML frontmatter for metadata:
```yaml
---
name: Skill Name
description: Brief description of when to use this skill
---
```

Followed by markdown content containing:
- Instructions for when and how to activate the skill
- Examples of trigger phrases
- Step-by-step workflow

## Available Skills

### Code Review

- **code-review-claude** — Native reviewer for Claude Code: adversarial pass, assumptions list, and optional refactored patch.
- **code-review-codex** — Native reviewer for Codex. Generic review must select the active runtime's reviewer.
- **code-review-gemini** — Deprecated migration reference. It must not be routed or invoked.

### Multi-Agent Roles

- **role-orchestrator** — Orchestrate PM → RD pipeline with subagent dispatch, project profile calibration, and user-approval gates
- **role-pm** — PM role: produce size-calibrated requirements artifacts (bullets → user stories → full PRD)
- **role-rd** — RD role: produce size-calibrated design artifacts (code plan → design doc → architecture doc)

### Design & Development Process

- **brainstorming** — Socratic design dialogue before any implementation; produces approved design doc
- **raise-the-bar** — User-invoked, experimental. Turns an outcome-first task into expert methods instead of role prompts, with an outside judge locked before changes and an unreasonable goal to draw out ideas
- **goal-preflight** — User-invoked, experimental, in `quality-gates` for Claude Code only. Prepares an unattended `/goal` run: turns a request into a checked brief and a completion check that drives the real product, and refuses to print the `/goal` line until every operation has evidence. With the user's consent, Codex and Grok read a filtered copy and look for wrong products that the check would still accept; each one is built and run before it counts
- **team-task** — User-invoked, experimental, in `quality-gates` for Claude Code only. One task with several AIs: Claude Code leads and is the only one that edits; Codex proposes, debates the plan at most twice and reviews the code for at most four rounds, and more only when the user agrees each time; omp adds one proposal, and so does Grok when the brief names its model; a new Claude subagent replaces Codex or omp when it is not installed, while Grok is simply absent. Scripts enforce approvals, call limits and what may be sent.
- The following skills are provided by the **superpowers plugin** (use `superpowers:skill-name` format): `test-driven-development`, `systematic-debugging`, `writing-plans`, `executing-plans`, `dispatching-parallel-agents`, `subagent-driven-development`, `requesting-code-review`, `receiving-code-review`, `finishing-a-development-branch`, `using-git-worktrees`, `writing-skills`

### Productivity & Analysis

- **activity-logger** — Record work activities for cross-session aggregation
- **lesson** — Record lessons learned (yours and the agent's) as one-file-per-lesson notes and load a short capped digest at session start across agents
- **session-start** — Resume unfinished handoffs across worktrees, delegating to a repo-local session-start when one exists
- **task-bootstrap** — Start a new task: run session-start, then create a branch and worktree (main, baseline or task mode), delegating to a repo-local *task-bootstrap when one exists
- **work-log-analyzer** — Query work logs and project history
- **code-story-teller** — Analyze git history to tell code evolution stories
- **pr-review-assistant** — Review pull requests with structured feedback
- **critical-research** — Falsification-first research that seeks counter-evidence before supporting evidence
- **tech-feasibility** — Evaluate whether a technology can solve a specific problem before committing to implementation
- **assumption-extractor** — Extract explicit and implicit assumptions from technical documents, classify by risk and verification status
- **micro-poc-validator** — Empirically validate technical assumptions through minimal code experiments (5-30 min spikes)
- **research-cross-validator** — Cross-validate technical claims using multiple independent strategies (docs, counter-evidence, source code)
- **tech-research-pipeline** — Orchestrate full 8-phase research workflow chaining all research skills with gate checks
- **research-synthesis** — Synthesize findings from multiple research skills into ADR-style decision documents
- **codebase-audit** — Claims-first audit: extract documentation claims and verify against code
- **narrative-auditor** — Audit external narratives against primary sources, or speak as user's AI proxy
- **report-generator** — Generate status reports, project summaries, and retrospectives from activity logs and git history
- **completion-gate** — Evidence-based verification + adversarial self-check before claiming done

### Content Generation

- **presentation-planner** — Narrative strategy and slide planning before presentation generation
- **interactive-presentation-generator** — Generate Marp/Slidev/reveal.js presentations
- **ui-design-analyzer** — Analyze UI/UX design from screenshots
- **md-translate** — Translate markdown files to English and Traditional Chinese; auto-detects source language; generates `-en.md` and `-zh.md`
- **pptx-to-md** — Convert PPTX/DOCX/XLSX/PDF to Markdown via Microsoft markitdown; supports single file, batch, and print-only modes
- **repo-sync** — Pull latest + submodule sync for any repo; generates What's New digest grouped by top-level directory or custom `.claude/repo-sync-roles.yaml`
- **git-status-tui** — User-invoked, in `repo-workflow` for Claude Code and Codex; needs Git and Perl. Read-only git status dashboard rendered as a box-drawing TUI panel; single-repo detail or parent-directory multi-repo overview. CJK-aware alignment, auto-degrades color to symbols, never fetches.
- **deai-voice-rewrite** — On-demand de-AI-ify + plain-language + Tom's-voice rewriter for outward-facing content (slides/blog/newsletter/posts). Two hard guards: fact-freeze (numbers/ports/filenames/identifiers never change) and flag-don't-fix (suspicious terms flagged for the user, not silently edited). Output = rewrite + fact-freeze checklist + flagged-terms list. Companion output-style `deai-tom` (tracked in this repo at `output-styles/deai-tom.md`, symlinked to `~/.claude/output-styles/`, toggled via `/config`) regulates ongoing responses using the same rules; SKILL.md is the single source of truth.

### Meta

- **skill-sync** — Optional, standalone (non-plugin) workflow; plugin users on Claude Code or Codex do not need it, and neither does Grok, which already reads `~/.claude/skills` and installed Claude Code plugins. One-way **mirror** of `~/.claude/skills/` to other agent folders (codex, gemini, cursor, antigravity, omp) via `rsync --delete` (target files not in source are removed); dry-run preview shows deletion count before `y/N` confirmation (defaults N); configurable via `.skill-sync-targets` (gitignored) and `.skill-sync-ignore` (committed, defaults include symlink protection for `spec-generator`)
- **skill-auditor** — Audit skills for quality, security, and best practices
- **skill-router** — Unified skill discovery and routing: smart match, category browse, workflow browse

## Deployment

- The `agent-skills-production` worktree (branch `production`) lives at `~/Development/harness/agent-skills-production`. Plugins read `main` directly. `production` still matters only for the files that are read from its worktree (legacy standalone mirrors aside; see the next bullet): `global/` (symlinked as `~/.claude/CLAUDE.md` and `~/.codex/AGENTS.md`), `output-styles/`, and `deai-voice-rewrite/` (read by the `deai-tom` output style). Changes to those three take effect only after they are merged into `production`. As of 2026-11-14, `~/.claude/skills` is no longer a symlink to it: it is a regular directory holding Claude-managed `synced/` buckets. Standalone entries that still point at `~/.claude/skills/...` (for example the old `skills-query` MCP server) are stale; the installed plugins replace them.
- Plugin users on Claude Code and Codex get skills through plugins and do not need `skill-sync`. Any existing `~/.codex/skills` and `~/.omp/agent/skills` contents are legacy rsync mirrors written earlier by `skill-sync` and are no longer maintained by this workflow. Only if you still use the standalone mirror: after `production` changes, run `skill-sync --dry-run`, review every write and deletion, and sync only after confirmation.
- New or modified Codex hooks (`~/.codex/hooks.json`) run only after they are approved in Codex.
- SessionStart hooks for `session-preferences` and `control-return` read the runtime's own installed copy, so a rule change is live only after the installed plugin is updated (or, for a standalone mirror, after `skill-sync`).
- A plugin under `plugins/<name>/` is installed through the `tomwangowa` marketplace, which reads `main`; it does not go through `production`. After a merge, users update with `claude plugin marketplace update tomwangowa` and `claude plugin update <name>@tomwangowa`, then start a new session.
- A plugin release under `plugins/<name>/` is tagged `<name>-v<version>` (for example `handoff-mod-v0.2.0`), because one repository holds several skills and plugins with separate version numbers.

## Creating New Skills

1. Create a new directory with a descriptive kebab-case name
   - Example: `api-tester`, `db-migrator`, `doc-generator`

2. Add a `SKILL.md` with YAML frontmatter:
   ```yaml
   ---
   name: "Skill Display Name"
   description: "Brief description of when to use this skill"
   ---
   ```

3. Add any supporting scripts in a `scripts/` subdirectory

4. Run `skill-auditor` to validate the new skill before committing

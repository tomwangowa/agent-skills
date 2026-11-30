# Release Notes

This file records meaningful changes by release batch. It is not a raw commit
log: entries should describe user-visible behavior, skill contracts, workflow
integration, or maintainer-facing repository changes.

## Label Definitions

Each entry uses two labels:

```text
[impact][area]
```

### Impact

- `major` — broad or contract-level change; may require migration or updated
  usage expectations. This does not automatically mean a SemVer MAJOR release.
- `minor` — backward-compatible capability or behavior expansion.
- `fix` — correction, synchronization, wording repair, or other narrow change.

### Area

- `core` — central skill behavior, workflow, or output contract
- `integration` — handoffs, routing, or cross-skill behavior
- `tooling` — scripts, catalogs, generators, or repository tooling
- `docs` — README, cheatsheet, roadmap, and other documentation
- `security` — security, privacy, license, or trust-boundary behavior

## Maintenance Rules

- Group changes by release batch, not by individual commit.
- Keep the `Unreleased` section at the top for the next release batch.
- Use SemVer with a `v` prefix: `vMAJOR.MINOR.PATCH`.
- Use `Added`, `Changed`, `Fixed`, `Deprecated`, `Removed`, and `Security`
  headings only when that release has entries in the category.
- Every Traditional Chinese entry must have a corresponding English entry in
  the same category with the same labels and meaning.
- Record meaningful changes rather than every commit. Include commit IDs when
  they clarify the release boundary or make a change easy to trace.
- A `major` impact label describes the scope of a change; only a breaking
  change to an established contract requires a SemVer MAJOR bump.

## [Unreleased]

### 繁體中文

#### Added

- `[minor][core]` 新增 `raise-the-bar`（`technical-decisions` 0.2.0，實驗性、僅由使用者呼叫）：先寫出以成果為主的任務，用專家方法取代角色扮演提示，在修改前鎖定外部評審，並以「不合理目標」引出點子。附帶 `scripts/judge.py` 與 `agents/openai.yaml`。

#### Fixed

- `[fix][security]` `secure-ai-development-gate` 的 `scan-secrets.sh`（`quality-gates` 0.2.3）改為掃描目標目前的檔案；目標是有 commit 的 repo 或 worktree 根目錄時，另外掃 git 歷史。原本 gitleaks 用 `detect --source`，只掃歷史，對非 git 目錄和尚未 commit 的檔案都回報 PASS；現在檔案用 `gitleaks dir`，歷史用 `gitleaks git`（8.19 以前改用 `detect --no-git` 與 `detect`）。trufflehog 改用 `filesystem` 掃檔案、`git` 掃歷史，兩者都加上 `--no-verification`，疑似秘密不再送去供應商的 API 驗證。被掃描的內容也無法再藏住自己的發現：gitleaks 改用內建規則，不讀目標的 `.gitleaks.toml`（使用者自己設定 `GITLEAKS_CONFIG` 或 `GITLEAKS_CONFIG_TOML` 時照用）；`gitleaks:allow` 與 `trufflehog:ignore` 註解一律不理會；執行腳本時所在目錄的 `.gitleaksignore` 不再套用；目標根目錄的 `.gitleaksignore` 無法關掉，有這個檔案時結果為 NEEDS_REVIEW（exit 2）。因此依本 repo CI 政策以這些機制處理誤報的 repo，在這裡會看到 CI 不報的發現。最低版本為 gitleaks 8.18.1（第一個有 `--ignore-gitleaks-allow` 的版本，8.18.x 走 `detect`）與 trufflehog 3.97.5（第一個有 `--no-ignore-tag` 的版本）；腳本會先從 `--help` 檢查這兩個旗標，更舊的版本不會執行掃描，而是印出需要的版本並回 exit 3，不會回報 PASS。
- `[fix][security]` `raise-the-bar`（`technical-decisions` 0.2.1）現在預設對每次 `preview` 掃描秘密，使用隨附的 `quality-gates` 0.2.3 `scan-secrets.sh` 副本。0.2.0 因為舊版腳本把非 git 目錄回報為乾淨，每次送出都帶 `--ack-unscanned` 而未經掃描。只跑了備援樣式掃描（未安裝 gitleaks 與 trufflehog）視為未掃描。`--no-secret-scanner` 可關閉掃描，此時 `send` 需要 `--ack-unscanned` 並取得使用者同意。

### English

#### Added

- `[minor][core]` Added `raise-the-bar` (`technical-decisions` 0.2.0, experimental, user-invoked only): states an outcome-first task, uses expert methods instead of role prompts, locks an outside judge before any change, and uses an unreasonable goal to draw out ideas. Ships `scripts/judge.py` and `agents/openai.yaml`.

#### Fixed

- `[fix][security]` `scan-secrets.sh` in `secure-ai-development-gate` (`quality-gates` 0.2.3) now scans the target's current files, and also its git history when the target is the root of a repository or worktree with commits. With `detect --source`, gitleaks scanned only history, so it reported PASS for directories outside git and for uncommitted files; it now uses `gitleaks dir` for files and `gitleaks git` for history (`detect --no-git` and `detect` before 8.19). trufflehog uses `filesystem` for files and `git` for history, both with `--no-verification`, so candidate secrets are no longer sent to provider APIs for verification. The scanned content can no longer hide its own findings: gitleaks uses its built-in rules instead of the target's `.gitleaks.toml` (a `GITLEAKS_CONFIG` or `GITLEAKS_CONFIG_TOML` set by the user is kept); `gitleaks:allow` and `trufflehog:ignore` comments are ignored; a `.gitleaksignore` in the directory the script runs from is no longer applied; a `.gitleaksignore` in the target root cannot be turned off, so its presence makes the result NEEDS_REVIEW (exit 2). A repository that silences false positives with these mechanisms, as this repository's CI policy allows, therefore gets findings here that CI does not report. Minimum versions are gitleaks 8.18.1 (the first with `--ignore-gitleaks-allow`; 8.18.x uses `detect`) and trufflehog 3.97.5 (the first with `--no-ignore-tag`); the script checks `--help` for these flags first, so an older scanner does not run: it prints the version it needs and gives exit 3, never a pass.
- `[fix][security]` `raise-the-bar` (`technical-decisions` 0.2.1) now secret-scans every `preview` by default, using a bundled copy of `quality-gates` 0.2.3's `scan-secrets.sh`. In 0.2.0 every send used `--ack-unscanned` and went out unscanned, because the older script reported directories outside git as clean. A scan that ran only the fallback pattern check (neither gitleaks nor trufflehog installed) counts as not scanned. `--no-secret-scanner` turns scanning off; `send` then needs `--ack-unscanned` and the user's approval.

## [v0.1.0] — 2026-09-21

**Release baseline:** `7a34b63`, `a249028`

### 繁體中文

#### Changed

- `[major][core]` 將 `deep-reading` 重整為漸進式閱讀流程，加入 Auto、Quick、Deep、Deep Dive 模式，以及文件來源、證據判定、推導、連結與保留重點等階段。
- `[major][integration]` 定義 `arxiv-digest` 與 `deep-reading` 的交接契約；深讀只在使用者確認 Step 5c 後啟動，沿用已驗證的 metadata，避免重複 digest，並把結果附加回同一份筆記。

#### Fixed

- `[fix][docs]` 更新 README、roadmap 與 cheatsheet，反映 `references/` runtime 指引和新的 `deep-reading` 整合方式。

### English

#### Changed

- `[major][core]` Reworked `deep-reading` into a progressive reading workflow with Auto, Quick, Deep, and Deep Dive modes, plus provenance, evidence verdicts, derivation, connection, and retention stages.
- `[major][integration]` Defined the handoff contract between `arxiv-digest` and `deep-reading`; deep reading starts only after the user confirms Step 5c, reuses verified metadata, avoids repeating the digest, and appends the result to the same note.

#### Fixed

- `[fix][docs]` Updated the README, roadmap, and cheatsheets to reflect `references/` runtime guidance and the new `deep-reading` integration.

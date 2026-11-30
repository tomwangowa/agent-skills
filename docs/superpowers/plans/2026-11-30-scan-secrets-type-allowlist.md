# scan-secrets type-allowlist fix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** gitleaks in `scan-secrets.sh` stops skipping images, fonts, documents and `gitleaks.toml`, and stops skipping a whole target that sits under a `node_modules`-like ancestor.

**Architecture:** ship a rules file (gitleaks v8.30.1 default minus four global path entries) next to the script and pass it with `--config`; run the files scan from inside the target on `.`. raise-the-bar carries identical copies.

**Tech Stack:** bash, gitleaks 8.18.1+, Python unittest.

**Spec:** `docs/superpowers/specs/2026-11-30-scan-secrets-type-allowlist-design.md`

> **Superseded in part:** reviews widened the change after this plan was written. The rules file also drops four filename path entries and the `gcp-api-key` example-key allowlist, and the files scan uses `pushd`, not a subshell. The spec (Decisions 1 and 3, Known limits) is the authority.

## Global Constraints

- Upstream source: gitleaks tag `v8.30.1`, `config/gitleaks.toml`, sha256 `e163e53b9e7e8a8511e77271e2b323ed057759542a6d988258afe3a1fa329caf`. A copy is in the scratchpad at `gitleaks-v8.30.1-default.toml` (path given in the dispatch).
- Remove exactly these four lines from the global `[allowlist]` `paths` array, nothing else:
  ```
      '''gitleaks\.toml''',
      '''(?i)\.(?:bmp|gif|jpe?g|png|svg|tiff?)$''',
      '''(?i)\.(?:eot|[ot]tf|woff2?)$''',
      '''(?i)\.(?:docx?|xlsx?|pdf|bin|socket|vsidx|v2|suo|wsuo|.dll|pdb|exe|gltf)$''',
  ```
- Header comment above the upstream text: source URL `https://github.com/gitleaks/gitleaks/blob/v8.30.1/config/gitleaks.toml`, the full gitleaks MIT License text (`Copyright (c) 2019 Zachary Rice`), the one change, and refresh steps (take the new tag's file, delete the same four entries, update both copies and the tests).
- `GITLEAKS_CONFIG` / `GITLEAKS_CONFIG_TOML` set by the user: no `--config` is passed, as now.
- Missing or unreadable bundled rules file (and no user config): print `ERROR: …gitleaks-rules.toml…`, `NOT VERIFIED: the gitleaks scan did not run.`, return exit `3`; gitleaks is not run for scanning.
- Exit codes and output formats are otherwise unchanged. Secrets never appear in output (`--redact`).
- Commit messages in Chinese, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Do not commit in this plan's tasks (the controller commits after review); do not stage the deletion of `skill-auditor/examples/sample-audit-report.md`.
- No full home paths in tracked files.

## Review Focus

1. Target is a single file → files scan runs in its directory on its basename; still blocked on a secret.
2. Target path is relative and the script is run from elsewhere → `cd` works; the script's work files use absolute paths, and finding summaries show paths relative to the target.
3. Target path contains spaces → quoted everywhere.
4. History scan is unchanged (still `git <target>` / `detect --source <target>`).
5. Legacy `detect --no-git --source .` path gets the same cwd treatment.

---

### Task 1: quality-gates scanner uses the bundled rules and scans from inside the target

**Files:**
- Create: `secure-ai-development-gate/scripts/gitleaks-rules.toml`
- Modify: `secure-ai-development-gate/scripts/scan-secrets.sh` (`run_gitleaks`)
- Test: `tests/test_scan_secrets.py`

**Interfaces:**
- Produces: `secure-ai-development-gate/scripts/gitleaks-rules.toml`, located by the script as `<directory of the script, resolved with pwd -P>/gitleaks-rules.toml`. Task 2 copies both files byte-for-byte.

- [ ] **Step 1: Write the failing tests**
  - STUB: on each non-`--help` call, also append `$PWD` to `"$STUB_LOG.cwd"`; add a helper `scan_cwds()` returning those lines.
  - `test_gitleaks_uses_bundled_rules`: plain dir, stub → the `--config` value of the files call equals `str(SCRIPT.parent / 'gitleaks-rules.toml')`.
  - Update `test_gitleaks_plain_dir_scans_files_only`, `test_gitleaks_repo_scans_files_and_history`, `test_gitleaks_single_file_scans_files_only`, `test_old_gitleaks_uses_detect`: files call is `['dir', '.']` (single file: `['dir', 'config.txt']`; legacy: `--source .`), and the files-call cwd resolves to the target (single file: its parent). History calls keep `str(target)`.
  - `test_gitleaks_relative_target_with_spaces`: target dir named `has space`, script run with a relative path from its parent → rc 0, files call `['dir', '.']`, cwd resolves to the target.
  - `test_gitleaks_missing_rules_file_is_an_error`: copy `scan-secrets.sh` alone into a temp dir and run that copy → rc 3, `gitleaks-rules.toml` and `NOT VERIFIED` in stdout, no `PASS`, `scan_calls()` empty.
  - `test_gitleaks_missing_rules_file_with_user_config_runs`: same copy with `GITLEAKS_CONFIG` set → rc 0, scan runs, no `--config`.
  - `test_bundled_rules_file`: the file contains none of the four removed lines, contains `'''(?:^|/)node_modules(?:/.*)?$''',`, contains `v8.30.1`, `MIT License`, `Copyright (c) 2019 Zachary Rice`; its text after the header equals the upstream text minus the four lines — express this by asserting it contains `[[rules]]` at least 200 times and `id = "github-pat"`.
  - `link()`: when `shutil.which(name)` is None and `name == 'gitleaks'`, use `os.environ['GITLEAKS_BIN']` if it is an executable file; otherwise skip as now.
  - Real-gitleaks tests (via `link('gitleaks')`, using `assert_blocked_without_leaking`):
    - `test_real_gitleaks_finds_secret_in_svg_and_png`: one dir with `a.svg` (`<svg><!-- github_token = TOKEN --></svg>`) → blocked; another with `a.png` (PNG magic bytes, then `\ngithub_token = TOKEN\n`) → blocked.
    - `test_real_gitleaks_finds_secret_under_node_modules_ancestor`: target `tmp/node_modules/proj` with `config.txt` holding the token → blocked.
    - `test_real_gitleaks_finds_svg_secret_in_history`: repo where `a.svg` with the token is committed, then removed, `git gc --prune=now` → blocked.

- [ ] **Step 2: Run and see them fail**

Run: `python3 -m unittest tests.test_scan_secrets -v`
Expected: the new/updated stub tests fail; the real svg/png/node_modules/history tests fail when gitleaks 8.30.1 is installed.

- [ ] **Step 3: Create the rules file** from the scratchpad upstream copy per Global Constraints (verify its sha256 first).

- [ ] **Step 4: Change `run_gitleaks`**
  - Replace the `printf '[extend]…'` config with the bundled file; error per Global Constraints when it is not a readable file.
  - Files scan: in a subshell, `cd` to the target (directory) or its parent (file) and pass `.` or the basename; `dir` and legacy `detect --no-git --source` both. `gitleaks_scan` writes reports to absolute `$WORK` paths, so it keeps working from the new cwd.
  - Update the comment block above it: why the bundled file (extend appends the default allowlist), why from inside the target.

- [ ] **Step 5: Run the tests**

Run: `python3 -m unittest tests.test_scan_secrets -v` and `bash -n secure-ai-development-gate/scripts/scan-secrets.sh`
Expected: all pass (real trufflehog tests may skip).

### Task 2: raise-the-bar copy, docs, packaging

**Files:**
- Create: `raise-the-bar/scripts/gitleaks-rules.toml` (copy)
- Modify: `raise-the-bar/scripts/scan-secrets.sh` (copy), `tests/test_raise_the_bar_judge.py` (identity test also compares the toml), `secure-ai-development-gate/SKILL.md`, `raise-the-bar/SKILL.md` (only if it describes gitleaks skip behaviour; check line ~175), `plugin-packages.json`, `.claude-plugin/marketplace.json` (and any other marketplace file holding these versions), `tests/test_plugin_packages.py` (`APPROVED_VERSIONS`), `RELEASE_NOTES.md`, `plugins/` (regenerated)

**Interfaces:**
- Consumes: Task 1's two files.

- [ ] **Step 1: Copy both files**; extend the identity test so it fails when either toml differs. Run `python3 -m unittest tests.test_raise_the_bar_judge` → pass.
- [ ] **Step 2: SKILL.md** (`secure-ai-development-gate`): replace "gitleaks uses its built-in rules" with the bundled rules file (built-in rules minus the type entries; a user config still wins); state what gitleaks still skips (dependency trees, lockfiles, build wrappers) and that gitleaks reads neither PDF nor Office content; a missing rules file is exit `3`.
- [ ] **Step 3: Packaging**: add `secure-ai-development-gate/scripts/gitleaks-rules.toml` to quality-gates and `raise-the-bar/scripts/gitleaks-rules.toml` to technical-decisions `runtime_resources`; quality-gates `0.2.3` → `0.2.4`, technical-decisions `0.2.1` → `0.2.2` everywhere the versions are pinned (`grep -rn '0\.2\.3\|0\.2\.1'` over manifests and tests, not over `plugins/` output); RELEASE_NOTES entry `[fix][security]` in Chinese and English in the file's existing format.
- [ ] **Step 4: Regenerate** with a temporary index (no commits), after `npm ci` in `skills-query-server` if `node_modules` is missing:
  ```bash
  T=$(mktemp "$TMPDIR/idx.XXXXXX"); cp "$(git rev-parse --git-path index)" "$T"; GIT_INDEX_FILE="$T" git add -A && GIT_INDEX_FILE="$T" python3 scripts/build_plugins.py --write; rm -f "$T"
  ```
- [ ] **Step 5: Verify**: `python3 -m unittest discover -s tests` → OK (report counts); `python3 scripts/build_plugins.py --check` (or the repo's equivalent) → outputs match.

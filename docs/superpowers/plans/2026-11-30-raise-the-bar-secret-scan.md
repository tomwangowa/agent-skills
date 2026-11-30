# raise-the-bar secret scanning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `judge.py preview` scans the isolated send directory by default with a bundled copy of quality-gates' `scan-secrets.sh`.

**Architecture:** A byte-identical copy of the scanner lives next to `judge.py`; `preview` uses it unless `--secret-scanner PATH` or `--no-secret-scanner` is given. A pattern-only fallback scan counts as not scanned.

**Tech Stack:** Python 3 standard library (`argparse`, `subprocess`, `unittest`), bash.

**Spec:** `docs/superpowers/specs/2026-11-30-raise-the-bar-secret-scan-design.md`

## Global Constraints

- Work in `~/Development/harness/worktrees/agent-skills/fix-raise-the-bar-secret-scan` only. Do not commit, stage, push or use `git stash`; the controller commits after review.
- Never stage a deletion of `skill-auditor/examples/sample-audit-report.md`.
- Tracked files must not contain a full home-directory path; write `~`.
- Test secrets are generated at runtime (`'ghp_' + 36 random letters/digits`); never commit a secret-like literal; never print a token value.
- Any real trufflehog run keeps `--no-verification` (the bundled script already does).
- The scanner copy is not edited: it must stay byte-identical to `secure-ai-development-gate/scripts/scan-secrets.sh`.
- Gemini is never used.

## Review Focus

1. The bundled script is missing from an installed plugin (omitted from `runtime_resources`): `preview` must fail with "secret scanner not found", never silently report "not scanned". Test: Task 2 Step 4 checks the built plugins contain the copy; the existing missing-scanner test covers the error.
2. The fixed judge prompt or schema trips the real scanner (false positive on every preview): Task 1 `test_real_gitleaks_clean_preview_is_scanned`.
3. The exit-5 message leaks the token: Task 1 `test_real_gitleaks_hit_refuses_without_leaking`.
4. The fallback marker text drifts from the script: Task 1 `test_default_preview_runs_bundled_scanner` uses the real copy, not a stub.
5. An agent omits every scanner flag: the default still scans (Task 1 `test_default_preview_runs_bundled_scanner`, API and CLI).

---

### Task 1: Default scanning in judge.py

**Files:**
- Create: `raise-the-bar/scripts/scan-secrets.sh` (copy with `cp -p secure-ai-development-gate/scripts/scan-secrets.sh raise-the-bar/scripts/scan-secrets.sh`)
- Modify: `raise-the-bar/scripts/judge.py` (`_scan` ~line 649, `preview` ~line 690, parser ~line 986, `_cmd_preview` ~line 1036)
- Test: `tests/test_raise_the_bar_judge.py`

**Interfaces:**
- Produces (module-level in judge.py):
  - `DEFAULT_SCANNER = Path(__file__).resolve().parent / 'scan-secrets.sh'`
  - `FALLBACK_MARKER = '[scanner] fallback pattern scan'`
  - `preview(run_dir, agent, model, writer_model, rubric, artifacts, scanner: Path | None = DEFAULT_SCANNER, max_cost=None)`; `scanner=None` means scanning is off.
  - CLI `preview`: mutually exclusive `--secret-scanner PATH` / `--no-secret-scanner`; neither → `DEFAULT_SCANNER`, read in `_cmd_preview` at call time.
- Exact notes (copy verbatim):
  - off: `'not scanned: secret scanning turned off (--no-secret-scanner)'`
  - fallback (exit 0 and `FALLBACK_MARKER in proc.stdout`): `'not scanned: only the fallback pattern scan ran; gitleaks and trufflehog are not installed'`
- `--secret-scanner` help: `'bash script run on the isolated directory instead of the bundled scan-secrets.sh (exit 0 clean, 2 secrets found)'`; `--no-secret-scanner` help: `'do not scan; preview reports not scanned and send needs --ack-unscanned'`. Remove the stale "Warning: quality-gates' scan-secrets.sh currently reports…" text.

- [ ] **Step 1: Keep existing tests hermetic.** Base setUp narrows PATH to `self.bin`, so the real script cannot run there. Make every existing preview that does not test scanning pass scanning off explicitly:
  - `PreviewSend.cli_preview`: append `'--no-secret-scanner'` unless `extra` already contains `'--secret-scanner'` or `'--no-secret-scanner'`.
  - `PreviewSend.preview` already passes `scanner=None`; keep it.
  - Direct `self.judge.preview(...)` calls without a scanner (around lines 151, 1032, 1075, 1101, 1209): pass `None` as the scanner.
  - Direct `self.cli('preview', ...)` calls (around lines 163, 720, 1218): add `'--no-secret-scanner'`.
  - Add at module level, before any PATH patch: `GITLEAKS = shutil.which('gitleaks')` and `SYSTEM_PATH = '/usr/bin:/bin'`.

- [ ] **Step 2: Write the failing tests** in `PreviewSend`:

```python
SCANNER_FALLBACK_CLEAN = """#!/usr/bin/env bash
echo "$1" > "$SCAN_LOG"
echo "[scanner] fallback pattern scan"
echo "PASS: no common secret patterns detected."
exit 0
"""

def test_bundled_scanner_matches_quality_gates(self):
    bundled = JUDGE.parent / 'scan-secrets.sh'
    self.assertEqual(self.judge.DEFAULT_SCANNER, bundled.resolve())
    self.assertEqual(bundled.read_bytes(),
                     (ROOT / 'secure-ai-development-gate/scripts/scan-secrets.sh').read_bytes())

def test_default_preview_runs_bundled_scanner(self):
    # Real bundled copy; no gitleaks/trufflehog on this PATH, so it falls back.
    with mock.patch.dict(os.environ, {'PATH': f'{self.bin}:{SYSTEM_PATH}'}):
        api = self.judge.preview(self.run_dir, 'codex', MODELS['codex'], 'claude-opus-5-5',
                                 self.rubric, [self.artifact])
        cli = self.cli('preview', '--run', str(self.run_dir), '--agent', 'codex', '--model',
                       MODELS['codex'], '--writer-model', 'claude-opus-5-5',
                       '--rubric', str(self.rubric), '--artifact', str(self.artifact))
    self.assertFalse(api['scanned'])
    self.assertEqual(api['scan_note'], 'not scanned: only the fallback pattern scan ran; '
                                       'gitleaks and trufflehog are not installed')
    self.assertEqual(cli.returncode, 0, cli.stderr)
    self.assertFalse(json.loads(cli.stdout)['scanned'])
    self.assertSendFails(api['preview_id'], 8)

def test_no_secret_scanner_flag(self):
    result = json.loads(self.cli_preview('--no-secret-scanner').stdout)
    self.assertFalse(result['scanned'])
    self.assertEqual(result['scan_note'], 'not scanned: secret scanning turned off (--no-secret-scanner)')
    self.assertFalse(self.scan_log.exists())

def test_scanner_flags_are_exclusive(self):
    result = self.cli_preview('--secret-scanner', str(self.scanner(SCANNER_CLEAN)), '--no-secret-scanner')
    self.assertCleanError(result)          # usage error, exit 1
    self.assertEqual(self.send_dirs(), [])

def test_fallback_pass_is_unscanned(self):
    result = self.preview(scanner=self.scanner(SCANNER_FALLBACK_CLEAN))
    self.assertFalse(result['scanned'])
    self.assertIn('fallback', result['scan_note'])
    self.assertSendFails(result['preview_id'], 8)
    self.judge.send(self.run_dir, result['preview_id'], ack_unscanned=True)
    self.assertEqual(len(self.run_calls()), 1)

@unittest.skipUnless(GITLEAKS, 'gitleaks is not installed')
def test_real_gitleaks_clean_preview_is_scanned(self):
    (self.bin / 'gitleaks').symlink_to(GITLEAKS)
    with mock.patch.dict(os.environ, {'PATH': f'{self.bin}:{SYSTEM_PATH}'}):
        result = self.judge.preview(self.run_dir, 'codex', MODELS['codex'], 'claude-opus-5-5',
                                    self.rubric, [self.artifact])
    self.assertTrue(result['scanned'], result['scan_note'])

@unittest.skipUnless(GITLEAKS, 'gitleaks is not installed')
def test_real_gitleaks_hit_refuses_without_leaking(self):
    token = 'ghp_' + ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(36))
    self.artifact.write_text(f'github_token = {token}\n')
    (self.bin / 'gitleaks').symlink_to(GITLEAKS)
    result = self.cli_preview('--secret-scanner', str(self.judge.DEFAULT_SCANNER),
                              env={**os.environ, 'PATH': f'{self.bin}:{SYSTEM_PATH}'})
    self.assertCleanError(result, code=5)
    self.assertNotIn(token, result.stdout + result.stderr)
    self.assertEqual(self.run_calls(), [])
```

  `cli_preview` must forward an `env=` keyword to `self.cli`. Use the file's existing `ROOT`/`JUDGE` constants (add `ROOT` if absent) and import `secrets`, `string` if absent. `assertSendFails`, `send_dirs`, `run_calls`, `scanner`, `SCANNER_CLEAN` already exist.

- [ ] **Step 3: Run to verify they fail**

Run: `python3 -m pytest -q tests/test_raise_the_bar_judge.py -k "bundled or default_preview or no_secret_scanner or exclusive or fallback_pass or real_gitleaks"`
Expected: FAIL (`scan-secrets.sh` copy missing, no `DEFAULT_SCANNER`, unknown `--no-secret-scanner`).

- [ ] **Step 4: Implement.** Copy the script (`cp -p`). In judge.py add the two constants, change `preview`'s default, handle `scanner is None` and the fallback marker in `_scan`, add the exclusive group, and map the flags in `_cmd_preview`. A preview's missing scanner file keeps the existing `secret scanner not found` error.

- [ ] **Step 5: Run the judge tests**

Run: `python3 -m pytest -q tests/test_raise_the_bar_judge.py`
Expected: all pass (the two real-gitleaks tests pass, or skip only when gitleaks is absent). If the clean real-gitleaks test fails because the fixed prompt or schema is reported as a secret, stop and report it; do not edit the scanner.

- [ ] **Step 6: Reverse checks** in a `mktemp -d` copy of the repo (never in the worktree): (a) make `preview`'s default `None` → `test_default_preview_runs_bundled_scanner` fails; (b) drop the fallback-marker check → `test_fallback_pass_is_unscanned` and `test_default_preview_runs_bundled_scanner` fail; (c) change one byte of the copy → `test_bundled_scanner_matches_quality_gates` fails. Record `shasum` of `raise-the-bar/scripts/judge.py` before and after to show the worktree is unchanged.

### Task 2: Docs, packaging and release

**Files:**
- Modify: `raise-the-bar/SKILL.md` (send step ~lines 160-177, report ~line 257, example ~line 289, exit-code rows 5 and 8 ~lines 304-306, limitation ~line 321)
- Modify: `docs/superpowers/specs/2026-11-28-expert-method-design.md:138-145`
- Modify: `docs/validation/expert-method/poc.md` ("Known issues" secret-scanning bullet, ~lines 65-71)
- Modify: `plugin-packages.json`, `.claude-plugin/marketplace.json`, `tests/test_plugin_packages.py` (`APPROVED_VERSIONS`), `RELEASE_NOTES.md`
- Regenerate: `plugins/claude/technical-decisions/`, `plugins/codex/technical-decisions/`

**Interfaces:**
- Consumes: Task 1's flags and notes, verbatim.

- [ ] **Step 1: SKILL.md.** Replace "Secret scanning is not used in this release…" with: `preview` scans the isolated directory with the bundled `scripts/scan-secrets.sh` (gitleaks 8.18.1+ or trufflehog 3.97.5+); show `scanned`/`scan_note`. The send command becomes `send --run "$R" --preview-id <id>`; add `--ack-unscanned` only when the preview says not scanned and the user, told the `scan_note`, approved that exact preview. A pattern-only fallback scan is not scanned. Report line: "scanned, or not scanned (`scan_note`) and sent with user-approved `--ack-unscanned`". Example step 3: plain `send`. Exit 5 row: refuse; list file and line, never the value; show the redacted summary; only the user may judge it a false positive, then `preview --no-secret-scanner`, a new approval and `send --ack-unscanned`; never turn scanning off on your own. Limitation line: artifacts are secret-scanned; a pattern-only scan or `--no-secret-scanner` sends unscanned only with the user's approval.

- [ ] **Step 2: Spec and PoC notes.** In `2026-11-28-expert-method-design.md` replace lines 138-145 ("judge.py can run a secret scanner … explicit user consent.") with two sentences: preview scans by default with the bundled copy of quality-gates' fixed `scan-secrets.sh`; see `2026-11-30-raise-the-bar-secret-scan-design.md` (supersedes the 2026-11-28 decision). Keep "Every send needs the user's approval of that preview." In `poc.md` replace the secret-scanning bullet with: fixed in technical-decisions 0.2.1 (quality-gates 0.2.3 scanner, bundled copy), pointing to the same spec.

- [ ] **Step 3: Package and release.** Add `"raise-the-bar/scripts/scan-secrets.sh"` after `"raise-the-bar/scripts/judge.py"` in technical-decisions' `runtime_resources`; version `0.2.0` → `0.2.1` in `plugin-packages.json`, `.claude-plugin/marketplace.json` and `APPROVED_VERSIONS`. Under `## [Unreleased]` → `#### Fixed`, add one `[fix][security]` entry in 繁體中文 and one in English: raise-the-bar (technical-decisions 0.2.1) now secret-scans every preview by default with a bundled copy of quality-gates 0.2.3's `scan-secrets.sh`; a pattern-only fallback scan counts as not scanned; `--no-secret-scanner` turns it off and sending then needs `--ack-unscanned` with the user's approval.

- [ ] **Step 4: Regenerate and check.**

```bash
(cd skills-query-server && npm ci --silent)
T=$(mktemp "$TMPDIR/idx.XXXXXX"); cp "$(git rev-parse --git-path index)" "$T"
GIT_INDEX_FILE="$T" git add -A && GIT_INDEX_FILE="$T" python3 scripts/build_plugins.py --write; rm -f "$T"
python3 scripts/build_plugins.py --check
python3 scripts/validate_skills_catalog.py --check
python3 scripts/check_plugin_release.py
for r in claude codex; do cmp raise-the-bar/scripts/scan-secrets.sh plugins/$r/technical-decisions/skills/raise-the-bar/scripts/scan-secrets.sh; done
git diff --cached --quiet && echo index-untouched
```

Expected: "Generated outputs match source", catalog exit 0, "Artifact integrity checks passed", both `cmp` silent, `index-untouched`.

- [ ] **Step 5: Full suite.** `python3 -m unittest discover -s tests` → `OK` (skips allowed). `git grep -n "$HOME"` over changed files → no hits.

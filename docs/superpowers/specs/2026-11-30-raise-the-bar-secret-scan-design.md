# raise-the-bar secret scanning design

Date: 2026-11-30. Status: approved by the user in brainstorming.
Supersedes the 2026-11-28 decision in
`2026-11-28-expert-method-design.md` that the release passes no secret
scanner.

## What we're building

`judge.py preview` scans the files of the isolated send directory for secrets
by default (the same bytes, staged under neutral names), with a copy of quality-gates' `scan-secrets.sh` (0.2.3) shipped inside
raise-the-bar. Before 0.2.3 that script reported non-git directories as clean,
so 0.2.0 sent every external judge request unscanned with `--ack-unscanned`.

## Decisions

1. **Script source.** `raise-the-bar/scripts/scan-secrets.sh` is a byte-for-byte
   copy of `secure-ai-development-gate/scripts/scan-secrets.sh`, listed in
   technical-decisions' `runtime_resources`. A test fails when the two differ,
   so a scanner fix must update both and bump both plugins. The packaging
   tool cannot reference another package's skill files
   (`scripts/plugin_packaging/render.py`), and symlinks are refused
   (`scripts/plugin_packaging/resources.py`).
2. **Default on.** With no scanner flag, `preview` runs the copy next to
   `judge.py` (`Path(__file__).parent / 'scan-secrets.sh'`).
   `--secret-scanner PATH` replaces it; `--no-secret-scanner` turns scanning
   off. The two flags are mutually exclusive. Turned off, the preview reports
   "not scanned: secret scanning turned off (--no-secret-scanner)".
3. **Fallback counts as unscanned.** When neither gitleaks nor trufflehog is
   installed, the script runs a regex pattern scan. If it exits 0 and its
   output contains `[scanner] fallback pattern scan`, the preview reports
   `scanned: false` with a note naming the reason. A test pins this marker to
   the script.

## Behaviour by scanner result

| Scanner result | Preview | Send |
|---|---|---|
| exit 0, gitleaks or trufflehog ran | `scanned: true` | allowed after the user approves the preview |
| exit 0, fallback pattern scan only | `scanned: false` | needs `--ack-unscanned` and the user's approval |
| exit 2 (finding or NEEDS_REVIEW) | refused, exit 5; output stays redacted | nothing to send |
| exit 3, other exit, timeout, cannot run | `scanned: false`, note gives the reason | needs `--ack-unscanned` and the user's approval |
| `--no-secret-scanner` | `scanned: false` | needs `--ack-unscanned` and the user's approval |

On exit 5 the agent shows the user the redacted finding summary; the
message maps each scanned `file-<n>.txt` to its copy name and source file.
Only the user may decide that it is a false positive and re-run the preview with
`--no-secret-scanner`; the agent never turns scanning off on its own.

## Changes

- `raise-the-bar/scripts/scan-secrets.sh`: new copy.
- `raise-the-bar/scripts/judge.py`: default scanner, `--no-secret-scanner`,
  fallback detection, `--help` text without the stale warning. The scanner
  runs on `.` inside a `scan-*` staging directory beside the send directory
  (never inside it), holding the same bytes as `file-<n>.txt`, and that
  directory is always removed: gitleaks' built-in allowlist skips paths
  such as `*.svg` or `*/node_modules/*`, so scanning the send copies, which
  keep their source extension, could pass a secret.
- `raise-the-bar/SKILL.md`: preview runs the scan; `send` uses
  `--ack-unscanned` only when the preview says not scanned and the user
  approved; exit 5 handling as above.
- `plugin-packages.json`: add the copy to technical-decisions'
  `runtime_resources`; technical-decisions 0.2.0 → 0.2.1, with the
  marketplace, approved-versions test, `RELEASE_NOTES.md`
  (`[fix][security]`, both languages) and regenerated `plugins/`.
- `2026-11-28-expert-method-design.md` and
  `docs/validation/expert-method/poc.md`: point to this decision.

## Testing

- Copy test: the two scripts are identical.
- Unit tests with stub scanners: default path used when no flag is given;
  `--no-secret-scanner`; the two flags together are refused; fallback marker
  with exit 0 is unscanned; exit 2 refuses; exit 3 is unscanned; send without
  `--ack-unscanned` after a fallback-only preview exits 8.
- Existing tests that expect "not scanned" pass `--no-secret-scanner` (or
  `scanner=None`) explicitly instead of relying on the old default.
- Real-scanner tests, skipped when gitleaks is not installed: a clean preview
  is `scanned: true` (the fixed judge prompt and schema raise no false
  positive); an artifact with a runtime-generated fake token is refused with
  exit 5 and the token never appears in the output.

## Out of scope

- Changing the scanner itself.
- Removing the duplicate copy through a build-time copy (approach B).
- Letting the user override exit 2 without re-running the preview.

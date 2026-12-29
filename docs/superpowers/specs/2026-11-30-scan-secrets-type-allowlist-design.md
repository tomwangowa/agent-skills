# scan-secrets: stop skipping files by type

Date: 2026-11-30. Status: approach chosen by the controller under the user's
standing instruction to use the recommended option.

## Problem

`scan-secrets.sh` 0.2.3 runs gitleaks with `[extend] useDefault = true`.
gitleaks appends the extended config's global allowlist to ours
(`config/config.go`, `extend()`: `c.Allowlists = append(c.Allowlists,
extensionConfig.Allowlists...)`), so no config that extends the default can
remove its path entries. Those entries skip, among others:

- `gitleaks\.toml`
- images: `(?i)\.(?:bmp|gif|jpe?g|png|svg|tiff?)$`
- fonts: `(?i)\.(?:eot|[ot]tf|woff2?)$`
- documents and binaries: `(?i)\.(?:docx?|xlsx?|pdf|bin|socket|vsidx|v2|suo|wsuo|.dll|pdb|exe|gltf)$`
- dependency trees, lockfiles and build wrappers (`node_modules`, `vendor/…`,
  `package-lock.json`, `gradlew`, Python `lib/` trees, …)

Measured with gitleaks 8.30.1: a token in `a.txt` is found; the same token
in `a.svg` (XML comment) or appended to `a.png` passes, both in the files scan
and in a committed-then-deleted `.svg` in the history scan. Paths are matched
as given, so a target passed as an absolute path under any `node_modules/`
ancestor passes with 0 findings.

## Decisions

1. **Bundled rules file.** `scripts/gitleaks-rules.toml` is gitleaks v8.30.1's
   `config/gitleaks.toml` with two changes, preceded by a header comment:
   source URL and tag, gitleaks' MIT notice in full, the changes, and how to
   refresh it.
   - Eight entries removed from the global `[allowlist].paths`: the four type
     entries above, plus the four name entries
     `(?:^|/)(?:angular|bootstrap|jquery(?:-?ui)?|plotly|swagger-?ui)[a-zA-Z0-9.-]*(?:\.min)?\.js(?:\.map)?$`,
     `(?:^|/)javascript\.json$`, `verification-metadata\.xml` and
     `Database.refactorlog`. They skip a file by its name whatever it
     contains, so `src/bootstrap.js` with a token passed.
   - The `[[rules.allowlists]]` block of rule `gcp-api-key` removed (its
     `regexes` array of 16 example Google API keys). With it, every copy of the
     toml was a finding for other scanners: trufflehog 3.99.8 reports 14
     `GoogleGeminiAPIKey` results per copy, CI runs trufflehog with `--fail`,
     and GitHub push protection may block the keys. Without it, gitleaks
     reports text that contains those keys (15 of the 16 under 8.30.1).

   The global `regexes` and `stopwords`, the dependency/lockfile path entries
   and every rule are kept. The script passes the file with `--config`
   instead of writing the `useDefault` file. `GITLEAKS_CONFIG` and
   `GITLEAKS_CONFIG_TOML` still win, as now.
2. **Keep the dependency entries.** Removing every path entry makes a scan of
   this repository take 26 s instead of 2–3 s and adds findings from
   `skills-query-server/node_modules`; every JS project would block. The type
   and name entries removed in Decision 1 are the ones most likely to hide
   first-party content; the kept entries are mostly dependency trees,
   lockfiles, build wrappers, Python library trees, `.gem` files and `.git`,
   but some of them also match by name (see Known limits).
3. **Scan from inside the target.** The files scan runs with the target as
   working directory and `.` as its source (a file target: its directory and
   its basename), so paths are target-relative and an ancestor named
   `node_modules`, `vendor` or `lib/python3.x` no longer matches. The history
   scan already uses repository-relative paths and is unchanged.
4. **Missing rules file is an error.** With no user config and the bundled
   file unreadable, the script prints `ERROR`, `NOT VERIFIED`, and exits `3`,
   without running gitleaks. It never falls back to the built-in config.
5. **raise-the-bar keeps an identical copy** of both files; the identity test
   covers the toml too.
6. **Old gitleaks.** 8.18.1 and 8.20.1 load the 8.30.1 file and find all four
   fixture tokens (verified). They do not know `[[rules.allowlists]]` (added
   in 8.21.0) and ignore it, which can only add findings. 8.30.1's
   `minVersion = "v8.25.0"` makes 8.21–8.24 log a warning, nothing else.

## Known limits (documented, not fixed)

Update 2026-12-28: the second point below (content skipped by its header) is
fixed for text that is not compressed, and so is the same gap for files with an
archive extension in their name. The script scans a padded copy of each
file that gitleaks reports as skipped, and needs gitleaks 8.27.0 or later,
the first version that reports them.

Measured with gitleaks 8.30.1 and the bundled rules.

- Now found (path skip removed): text in `.svg`, files with an image, font,
  Office, PDF or binary extension whose content is text, text after a PNG or
  JPEG header, and `src/bootstrap.js` and the other names removed in
  Decision 1.
- gitleaks itself skips content it detects from its header as binary or as a
  document, whatever the file name: PDF (`%PDF`), executables (PE/MZ, ELF,
  Mach-O), OLE Office (`.doc`, `.xls`), `.docx` and `.xlsx` (even with
  `--max-archive-depth`), TrueType and OpenType fonts, SQLite, and gzip and
  other archives; archives are opened only with `--max-archive-depth`, which
  the script does not set. trufflehog finds the `.docx` case.
- Still skipped by path whatever the content: `node_modules`,
  `bower_components`, Go `vendor/` module paths (`vendor/modules.txt`,
  `vendor/github.com/…` and the like), `vendor/bundle|ruby`, lockfiles
  (`package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`, `npm-shrinkwrap.json`,
  `deno.lock`, `Pipfile.lock`, `poetry.lock`, `gradle.lockfile`),
  any name ending in `go.mod`/`go.sum`/`go.work`/`go.work.sum` (so
  `ergo.mod` too), build wrappers (`gradlew`, `mvnw`,
  `MavenWrapperDownloader.java`), `lib/` or `lib64/` under any directory
  named `env`/`venv`/`virtualenv` (any case), `lib/python*` and
  `*.dist-info` trees, any `.gem` file and `.git`. A plain `vendor/foo/x.env`
  is scanned. A target can therefore still hide content under those paths.
- Symlinks (existing behaviour, not changed here): a single-file target that
  is a symlink, and symlinks inside a directory target, are not followed by
  gitleaks or trufflehog, so content reached only through a symlink is not
  scanned. A target that is itself a symlink to a directory is scanned by
  gitleaks (pinned by a real-gitleaks test); trufflehog does not follow it
  and reports PASS.
- Finding summaries show paths relative to the target.
- The rules are frozen at v8.30.1 regardless of the installed gitleaks.
- The bundled toml matches itself once under gitleaks (the
  `aws-amazon-bedrock-api-key-short-lived` regex literal), so scanning a tree
  that contains the plugin reports it. The PR's CI scan also flags the
  changed `.source.json` hash lines; both need commit-scoped
  `.gitleaksignore` fingerprints in a follow-up commit, as the CI policy
  allows, so CI fails once before that commit. trufflehog 3.99.8
  reports nothing in it once the `gcp-api-key` allowlist is removed.

## Changes

- `secure-ai-development-gate/scripts/gitleaks-rules.toml` (new) and the
  `run_gitleaks` changes in `scan-secrets.sh`. Because the files scan now
  changes directory, the script also unsets `CDPATH` (an exported one made a
  relative target resolve to a same-named directory elsewhere) and reports a
  target it cannot enter as `NOT VERIFIED`, exit `3`.
- `raise-the-bar/scripts/`: identical copies of both files.
- `tests/test_scan_secrets.py`: stub tests (config path, cwd and `.`, file
  target, missing rules file, user config, `CDPATH`, a target it cannot
  enter); real-gitleaks tests for `.svg`, `.png`, `src/bootstrap.js`, a
  `node_modules` ancestor, a symlink-to-directory target and a history
  `.svg`. `link('gitleaks')`
  falls back to an executable `GITLEAKS_BIN`, so CI runs the real gitleaks
  tests on pull requests (CI's trufflehog 3.97.4 is below the floor, so trufflehog stays
  `shutil.which` only).
- `tests/test_raise_the_bar_judge.py`: the identity test covers the toml.
- Rules-file test: none of the eight removed path entries and no example
  key line (`'''AIza…`), the `node_modules` and `go.(mod|sum|work)` entries
  kept, header names v8.30.1 and the MIT notice.
- `secure-ai-development-gate/SKILL.md`: the rules file, what is still
  skipped, the PDF/Office limit.
- Packaging: both toml files in `runtime_resources`; quality-gates 0.2.3 →
  0.2.4, technical-decisions 0.2.1 → 0.2.2; marketplace,
  `APPROVED_VERSIONS`, `RELEASE_NOTES.md` (`[fix][security]`, both
  languages), regenerated `plugins/`.

## Out of scope

- Archive or PDF text extraction.
- Changing the trufflehog path.
- Auto-refreshing the rules from the installed gitleaks.

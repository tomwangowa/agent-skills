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
- `[minor][integration]` `session-preferences` 0.1.8 新增常駐模組 `session-naming.md`：接手 handoff 時與收尾時，agent 會順帶建議一個 `專案 類型 具體主題` 格式的 session 名稱，類型限 `除錯`、`功能`、`審查`、`研究`、`交接`、`簡報`、`回覆`。Claude Code 附上可直接貼上的 `/rename <名稱>`；Codex 請使用者執行 `/rename` 後輸入名稱。repo 擁有者的全域指示來源 `global/CLAUDE.md` 與 `global/AGENTS.md` 也加上同一段規則。

#### Fixed

- `[fix][security]` `secure-ai-development-gate` 的 `scan-secrets.sh`（`quality-gates` 0.2.3）改為掃描目標目前的檔案；目標是有 commit 的 repo 或 worktree 根目錄時，另外掃 git 歷史。原本 gitleaks 用 `detect --source`，只掃歷史，對非 git 目錄和尚未 commit 的檔案都回報 PASS；現在檔案用 `gitleaks dir`，歷史用 `gitleaks git`（8.19 以前改用 `detect --no-git` 與 `detect`）。trufflehog 改用 `filesystem` 掃檔案、`git` 掃歷史，兩者都加上 `--no-verification`，疑似秘密不再送去供應商的 API 驗證。被掃描的內容也無法再用設定檔、行內註解或 ignore 檔藏住自己的發現：gitleaks 改用內建規則，不讀目標的 `.gitleaks.toml`（使用者自己設定 `GITLEAKS_CONFIG` 或 `GITLEAKS_CONFIG_TOML` 時照用）；`gitleaks:allow` 與 `trufflehog:ignore` 註解一律不理會；執行腳本時所在目錄的 `.gitleaksignore` 不再套用；目標根目錄的 `.gitleaksignore` 無法關掉，有這個檔案時結果為 NEEDS_REVIEW（exit 2）。因此依本 repo CI 政策以這些機制處理誤報的 repo，在這裡會看到 CI 不報的發現。最低版本為 gitleaks 8.18.1（第一個有 `--ignore-gitleaks-allow` 的版本，8.18.x 走 `detect`）與 trufflehog 3.97.5（第一個有 `--no-ignore-tag` 的版本）；腳本會先從 `--help` 檢查這兩個旗標，更舊的版本不會執行掃描，而是印出需要的版本並回 exit 3，不會回報 PASS。
- `[fix][security]` `raise-the-bar`（`technical-decisions` 0.2.1）現在預設對每次 `preview` 掃描秘密，使用隨附的 `quality-gates` 0.2.3 `scan-secrets.sh` 副本。0.2.0 因為舊版腳本把非 git 目錄回報為乾淨，每次送出都帶 `--ack-unscanned` 而未經掃描。只跑了備援樣式掃描（未安裝 gitleaks 與 trufflehog）視為未掃描。`--no-secret-scanner` 可關閉掃描，此時 `send` 需要 `--ack-unscanned` 並取得使用者同意。
- `[fix][security]` `secure-ai-development-gate` 的 `scan-secrets.sh`（`quality-gates` 0.2.4）的 gitleaks 不再依檔名或副檔名略過這些檔案。gitleaks 內建規則會依路徑略過圖片（含 `.svg`）、字型、Office、PDF 與二進位副檔名的檔案、名稱像隨附 JavaScript 函式庫的檔案（如 `bootstrap*.js`、`jquery*.js`）、`javascript.json`、`verification-metadata.xml`、`Database.refactorlog` 與 `gitleaks.toml`，所以放在這些檔案裡的秘密，原本掃不出來。腳本現在改用隨附的 `scripts/gitleaks-rules.toml`：這是 gitleaks v8.30.1 的內建規則，移除上述八項全域略過路徑，並移除 `gcp-api-key` 規則中列出範例金鑰的 allowlist（trufflehog 會把這些範例金鑰回報為發現，GitHub push protection 也可能擋下）；使用者設定 `GITLEAKS_CONFIG` 或 `GITLEAKS_CONFIG_TOML` 時仍以使用者的設定為準。規則固定在 v8.30.1，不隨已安裝的 gitleaks 版本變動。找不到或讀不到規則檔、又沒有使用者設定時，印出 `NOT VERIFIED` 並回 exit 3，不會改用內建規則。檔案掃描現在會先進入目標目錄再掃；目標是單一檔案時，掃它所在的目錄中的那個檔案。發現摘要中的檔案路徑現在是相對於掃描目標的路徑。進不了目標目錄時，印出 `NOT VERIFIED` 並回 exit 3；環境中匯出的 `CDPATH` 不再影響相對路徑的目標。現在掃得到：`.svg` 中的文字、取了圖片／字型／Office／PDF／二進位副檔名但內容是文字的檔案、PNG 或 JPEG 檔頭之後的文字，以及 `src/bootstrap.js` 等上述名稱的檔案。限制：gitleaks 會依檔頭把內容判為二進位或文件而略過，與檔名無關：PDF（`%PDF`）、執行檔（PE、ELF、Mach-O）、OLE 格式的 Office 檔（`.doc`、`.xls`）、`.docx` 與 `.xlsx`（加 `--max-archive-depth` 也一樣）、TrueType／OpenType 字型、SQLite 與 gzip 等壓縮檔；壓縮檔要加 `--max-archive-depth` 才會展開，腳本未設定。trufflehog 可掃出 `.docx` 內的秘密。保留的路徑規則仍會略過這些路徑，不論內容：`node_modules`、`bower_components`、Go 的 `vendor/` 模組路徑（`vendor/modules.txt`、`vendor/github.com/…` 等）、`vendor/bundle`／`vendor/ruby`、lockfile（`package-lock.json`、`yarn.lock`、`pnpm-lock.yaml`、`npm-shrinkwrap.json`、`deno.lock`、`Pipfile.lock`、`poetry.lock`、`gradle.lockfile`）、名稱結尾為 `go.mod`／`go.sum`／`go.work`／`go.work.sum` 的任何檔案（例如 `ergo.mod`）、build wrapper（`gradlew`、`mvnw`、`MavenWrapperDownloader.java`）、任何名為 `env`、`venv`、`virtualenv`（不分大小寫）的目錄下的 `lib/` 或 `lib64/`、`lib/python*` 與 `*.dist-info` 目錄、任何 `.gem` 檔與 `.git`；一般的 `vendor/foo/x.env` 仍會被掃。因此目標仍可把內容放在這些路徑下藏起來。符號連結（既有行為，此次未變）：gitleaks 與 trufflehog 都不會跟隨本身是符號連結的單一檔案目標，也不會跟隨目錄目標內的符號連結，只能經由符號連結讀到的內容不會被掃；目標本身是指向目錄的符號連結時，gitleaks 會掃，trufflehog 不會跟隨而回報 PASS。掃描含此外掛本身的目錄時，gitleaks 會把規則檔回報一次（檔內有一條規則的 regex 文字）；trufflehog 3.99.8 對規則檔沒有回報。gitleaks 預設規則所列的 Google API 範例金鑰，現在即使不在賦值中也會被回報。
- `[fix][security]` `raise-the-bar`（`technical-decisions` 0.2.2）隨附的 `scan-secrets.sh` 同步為 `quality-gates` 0.2.4 的版本，並在旁邊附上 `scripts/gitleaks-rules.toml`。`preview` 原本就是把每個檔案以 `file-<n>.txt` 的名稱暫存後再掃，所以路徑略過原本就不影響 `preview`；規則檔的其他變動見 `quality-gates` 0.2.4 那則。
- `[fix][security]` `secure-ai-development-gate` 的 `scan-secrets.sh`（`quality-gates` 0.2.5）掃描前會先把本身是符號連結的目標（檔案或目錄）解析成實際路徑，gitleaks、trufflehog 與備援樣式掃描都改讀實際內容。原本 gitleaks 不會跟隨本身是符號連結的單一檔案目標，trufflehog 對符號連結的檔案或目錄目標都不跟隨，結果都是誤報 PASS。目錄目標一律以 `cd -P` 正規化（結尾加了斜線的 `link/` 不算符號連結，也一樣處理）；檔案目標以 `readlink` 逐層跟隨連結，相對的連結值依連結所在的目錄解讀，最多 40 層；macOS 內建的 `/bin/bash` 3.2 也能執行。參數本身是符號連結時（忽略結尾斜線），在 `Secret scan target:` 下一行另外印出 `Resolved target:`；`.`、相對目錄，或只因上層目錄是連結而改變的路徑（如 macOS 的 `/var`）也會解析，但不多印這行。之後的歷史偵測、`.gitleaksignore` 檢查與各項掃描都用實際路徑。斷掉的連結或連結迴圈回 exit 3。解析後的路徑必須與參數指向同一個檔案（`-ef`），且本身不能是符號連結，否則印出 `ERROR: cannot resolve … (does a name end in a newline?).` 與 NOT VERIFIED 並回 exit 3：`$(...)` 會吃掉名稱結尾的換行：0.2.4 中，gitleaks 掃名稱以換行結尾的單一檔案目標時，會改掃旁邊同名但不含換行的乾淨檔案或不存在的路徑而回報 PASS；新的解析步驟若不加這道檢查，也會把同樣的錯誤帶到 trufflehog 與目錄目標。這類目標現在一律回 exit 3，包括 trufflehog 原本掃得到的情況。誘餌若是指向真正項目的符號連結（如 `d -> $'d\n'`），inode 相同、能通過 `-ef`，但 trufflehog 不跟隨符號連結目標，所以另外要求解析結果不是符號連結。名為 `-` 的目錄不再被 `cd` 當成 `$OLDPWD`。備援掃描改為進入目錄目標內掃 `.`，實際名稱是 `build`、`vendor`、`dist`、`node_modules` 或 `.git` 的目標，不再被自己的 `--exclude-dir` 整個略過而回報 PASS；目錄目標的備援發現路徑因此改為相對於目標（如 `./c.txt`，原本是 `src/c.txt` 或絕對路徑）。進不了目標目錄時，現在在選定掃描工具前就印出 `NOT VERIFIED: the secret scan did not run.` 並回 exit 3（原本 gitleaks 印的是 `NOT VERIFIED: the gitleaks scan did not run.`）。限制：目錄目標內的符號連結仍不會被跟隨，只能經由這些連結讀到的內容不會被掃；單一檔案目標會不會被路徑規則略過（如 `package-lock.json`），現在看的是連結最終指向的檔名。
- `[fix][security]` `raise-the-bar`（`technical-decisions` 0.2.3）隨附的 `scan-secrets.sh` 同步為 `quality-gates` 0.2.5 的版本。`preview` 以 `.` 為目標掃描暫存目錄，判定結果不變；trufflehog 的發現行現在顯示解析後的絕對路徑，備援掃描的發現行仍是相對於暫存目錄的 `./file-<n>.txt`。
- `[fix][security]` `secure-ai-development-gate` 的 `scan-secrets.sh`（`quality-gates` 0.2.5，`raise-the-bar` 隨附副本見 `technical-decisions` 0.2.3）的備援樣式掃描，在目標是單一檔案且使用 `rg` 時，不再印出秘密原文。`rg`（以及 GNU `grep`）只拿到一個檔案時會省略檔名，發現行變成 `行號:內容`，摘要原本只印前兩欄，結果把內容（含秘密）印到輸出中。現在 `rg` 加上 `--with-filename`、`grep` 加上 `-H`，發現行一律是 `路徑:行號:內容`，摘要只印路徑與行號。此問題在本版之前就存在。

### English

#### Added

- `[minor][core]` Added `raise-the-bar` (`technical-decisions` 0.2.0, experimental, user-invoked only): states an outcome-first task, uses expert methods instead of role prompts, locks an outside judge before any change, and uses an unreasonable goal to draw out ideas. Ships `scripts/judge.py` and `agents/openai.yaml`.
- `[minor][integration]` `session-preferences` 0.1.8 adds an always-loaded `session-naming.md` module: at handoff start and at wrap-up, the agent suggests in passing a session name in the form `<project> <type> <topic>`, with the type limited to `除錯`, `功能`, `審查`, `研究`, `交接`, `簡報` and `回覆`. Claude Code gets a paste-ready `/rename <name>`; in Codex the agent asks the user to run `/rename` and enter the name. The repository owner's global instruction sources, `global/CLAUDE.md` and `global/AGENTS.md`, carry the same rule.

#### Fixed

- `[fix][security]` `scan-secrets.sh` in `secure-ai-development-gate` (`quality-gates` 0.2.3) now scans the target's current files, and also its git history when the target is the root of a repository or worktree with commits. With `detect --source`, gitleaks scanned only history, so it reported PASS for directories outside git and for uncommitted files; it now uses `gitleaks dir` for files and `gitleaks git` for history (`detect --no-git` and `detect` before 8.19). trufflehog uses `filesystem` for files and `git` for history, both with `--no-verification`, so candidate secrets are no longer sent to provider APIs for verification. The scanned content can no longer hide its own findings through config files, inline comments or ignore files: gitleaks uses its built-in rules instead of the target's `.gitleaks.toml` (a `GITLEAKS_CONFIG` or `GITLEAKS_CONFIG_TOML` set by the user is kept); `gitleaks:allow` and `trufflehog:ignore` comments are ignored; a `.gitleaksignore` in the directory the script runs from is no longer applied; a `.gitleaksignore` in the target root cannot be turned off, so its presence makes the result NEEDS_REVIEW (exit 2). A repository that silences false positives with these mechanisms, as this repository's CI policy allows, therefore gets findings here that CI does not report. Minimum versions are gitleaks 8.18.1 (the first with `--ignore-gitleaks-allow`; 8.18.x uses `detect`) and trufflehog 3.97.5 (the first with `--no-ignore-tag`); the script checks `--help` for these flags first, so an older scanner does not run: it prints the version it needs and gives exit 3, never a pass.
- `[fix][security]` `raise-the-bar` (`technical-decisions` 0.2.1) now secret-scans every `preview` by default, using a bundled copy of `quality-gates` 0.2.3's `scan-secrets.sh`. In 0.2.0 every send used `--ack-unscanned` and went out unscanned, because the older script reported directories outside git as clean. A scan that ran only the fallback pattern check (neither gitleaks nor trufflehog installed) counts as not scanned. `--no-secret-scanner` turns scanning off; `send` then needs `--ack-unscanned` and the user's approval.
- `[fix][security]` In `scan-secrets.sh` of `secure-ai-development-gate` (`quality-gates` 0.2.4), gitleaks no longer skips these files by name or extension. gitleaks' built-in rules skip by path images (including `.svg`), fonts, Office, PDF and binary extensions, files named like bundled JavaScript libraries (such as `bootstrap*.js` and `jquery*.js`), `javascript.json`, `verification-metadata.xml`, `Database.refactorlog` and `gitleaks.toml`, so a secret placed in one of those files was not found. The script now uses a bundled `scripts/gitleaks-rules.toml`: gitleaks v8.30.1's built-in rules with those eight global path skips removed, and with the `gcp-api-key` rule's allowlist of example keys removed (trufflehog reports those example keys as findings, and GitHub push protection may block them). A `GITLEAKS_CONFIG` or `GITLEAKS_CONFIG_TOML` set by the user still takes precedence. The rules stay at v8.30.1 whatever gitleaks version is installed. If the rules file is missing or unreadable and no user config is set, the script prints `NOT VERIFIED` and gives exit 3 instead of falling back to the built-in rules. The files scan now runs from inside the target; for a single-file target it scans that file in its directory, and finding summaries now show file paths relative to the target. If the script cannot enter the target directory, it prints `NOT VERIFIED` and gives exit 3; an exported `CDPATH` no longer affects a relative target. Now found: text in `.svg` files, files with an image, font, Office, PDF or binary extension whose content is text, text after a PNG or JPEG header, and files such as `src/bootstrap.js` with the other names above. Limits: gitleaks skips content it detects from its header as binary or as a document, whatever the file is named: PDF (`%PDF`), executables (PE, ELF, Mach-O), OLE Office files (`.doc`, `.xls`), `.docx` and `.xlsx` (even with `--max-archive-depth`), TrueType and OpenType fonts, SQLite, and gzip and other archives; archives are opened only with `--max-archive-depth`, which the script does not set. trufflehog finds the `.docx` case. The kept path entries still skip these paths, whatever the content: `node_modules`, `bower_components`, Go `vendor/` module paths (`vendor/modules.txt`, `vendor/github.com/…` and the like), `vendor/bundle` and `vendor/ruby`, lockfiles (`package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`, `npm-shrinkwrap.json`, `deno.lock`, `Pipfile.lock`, `poetry.lock`, `gradle.lockfile`), any file whose name ends in `go.mod`, `go.sum`, `go.work` or `go.work.sum` (such as `ergo.mod`), build wrappers (`gradlew`, `mvnw`, `MavenWrapperDownloader.java`), `lib/` or `lib64/` under any directory named `env`, `venv` or `virtualenv` (any case), `lib/python*` and `*.dist-info` trees, any `.gem` file, and `.git`; a plain `vendor/foo/x.env` is scanned. A target can therefore still hide content under those paths. Symlinks (existing behaviour, not changed here): neither gitleaks nor trufflehog follows a single-file target that is a symlink or symlinks inside a directory target, so content reached only through a symlink is not scanned; a target that is itself a symlink to a directory is scanned by gitleaks, while trufflehog does not follow it and reports PASS. Scanning a tree that contains the plugin itself reports the rules file once under gitleaks, because one rule's regex text is in it; trufflehog 3.99.8 reports nothing in it. gitleaks now also reports the example Google API keys listed in its default rules, even outside an assignment.
- `[fix][security]` The `scan-secrets.sh` bundled with `raise-the-bar` (`technical-decisions` 0.2.2) is synced to `quality-gates` 0.2.4's version, and `scripts/gitleaks-rules.toml` is shipped beside it. `preview` already staged each file as `file-<n>.txt` before scanning, so the path skips never applied to it; for the other rule changes, see the `quality-gates` 0.2.4 entry.
- `[fix][security]` `scan-secrets.sh` in `secure-ai-development-gate` (`quality-gates` 0.2.5) now resolves a target that is itself a symlink (to a file or a directory) to its real path before scanning, so gitleaks, trufflehog and the fallback pattern scan read the real content. gitleaks did not follow a single-file target that is a symlink, and trufflehog followed neither a symlinked file nor a symlinked directory target; both reported a false PASS. A directory target is always canonicalized with `cd -P` (`link/` with a trailing slash fails `-L` but names a symlink all the same); for a file target the chain of links is followed with `readlink`, a relative link value read against the directory the link sits in, up to 40 hops. It runs under macOS's `/bin/bash` 3.2. When the argument itself names a symlink (trailing slashes ignored), a `Resolved target:` line follows `Secret scan target:`; `.`, a relative folder, or a path that changes only because an ancestor is a link (such as macOS `/var`) is resolved too but adds no line. History detection, the `.gitleaksignore` check and every scan use the real path. A dangling link or a link loop gives exit 3. The resolved path must name the same file as the argument (`-ef`) and must not itself be a symlink; otherwise the script prints `ERROR: cannot resolve … (does a name end in a newline?).` and NOT VERIFIED and gives exit 3. `$(...)` drops a trailing newline from a name: in 0.2.4, gitleaks given a single-file target whose name ends in a newline scanned a clean neighbour with the same name minus the newline, or a path that does not exist, and reported PASS; without the check, the new resolution step would have carried the same mistake to trufflehog and to directory targets. Such targets now always give exit 3, including cases trufflehog used to block. A decoy that is a symlink to the real entry (such as `d -> $'d\n'`) has the same inode and passes `-ef`, but trufflehog does not follow a symlinked target, hence the second condition. A directory named `-` is no longer taken by `cd` as `$OLDPWD`. The fallback pattern scan now enters a directory target and scans `.`, so a target whose real name is `build`, `vendor`, `dist`, `node_modules` or `.git` is no longer skipped whole by its own `--exclude-dir` and reported as PASS; fallback finding paths for a directory target are therefore relative to the target (such as `./c.txt`, previously `src/c.txt` or an absolute path). A target directory the script cannot enter now prints `NOT VERIFIED: the secret scan did not run.` before a scanner is chosen and gives exit 3 (gitleaks printed `NOT VERIFIED: the gitleaks scan did not run.`). Limits: symlinks inside a directory target are still not followed, so content reached only through them is not scanned; whether a single-file target is skipped by a path rule (such as `package-lock.json`) now depends on the name of the file the link finally points to.
- `[fix][security]` The `scan-secrets.sh` bundled with `raise-the-bar` (`technical-decisions` 0.2.3) is synced to `quality-gates` 0.2.5's version. `preview` scans its staging folder with `.` as the target. The verdict is unchanged; trufflehog finding lines now show the resolved absolute path, while fallback finding lines stay relative to the staging folder (`./file-<n>.txt`).
- `[fix][security]` The fallback pattern scan in `scan-secrets.sh` of `secure-ai-development-gate` (`quality-gates` 0.2.5; the copy bundled with `raise-the-bar` is in `technical-decisions` 0.2.3) no longer prints the raw secret when the target is a single file and `rg` is used. Given one file, `rg` (and GNU `grep`) leaves the file name out, so a finding line was `LINE:CONTENT`; the summary prints the first two fields, which put the content, secret included, in the output. `rg` now runs with `--with-filename` and `grep` with `-H`, so every finding line is `PATH:LINE:CONTENT` and the summary prints only the path and line. The problem predates this release.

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

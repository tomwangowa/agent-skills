#!/usr/bin/env bash

set -euo pipefail
# An exported CDPATH would make `cd` and `pushd` with a relative target enter a
# directory of the same name elsewhere, so a different directory got scanned.
unset CDPATH

TARGET="${1:-.}"

EXIT_OK=0
EXIT_FINDING=2
EXIT_ERROR=3

if [[ ! -e "$TARGET" ]]; then
  echo "ERROR: target does not exist: $TARGET"
  exit "$EXIT_ERROR"
fi

# The scanners do not follow a target that is a symlink: gitleaks skips a
# symlinked file and trufflehog skips a symlinked file or directory, and both
# then report PASS. The target is therefore replaced by its real path before
# anything reads it. A directory is always canonicalized, because `link/` with
# a trailing slash is not `-L` yet still names a symlink. For a file, the chain
# of links on the last component is followed with plain `readlink` (macOS has
# neither `readlink -f` nor `realpath` by default); a relative link value is
# read against the directory the link sits in, and `..` is left for the kernel
# and `cd -P` to resolve physically. Symlinks inside a directory target are
# still not followed. Dangling links and loops already failed the `-e` check,
# so the hop cap only guards against links changed between that check and
# this loop.
SYMLINK_HOP_LIMIT=40
cannot_resolve() {
  echo "ERROR: $1"
  echo "NOT VERIFIED: the secret scan did not run."
  exit "$EXIT_ERROR"
}
# Prints the physical path of a directory. A relative name gets "./" first:
# `cd -- -` would enter $OLDPWD instead of a directory named "-".
physical_dir() {
  local dir="$1"
  case "$dir" in
    /*) ;;
    *) dir="./$dir" ;;
  esac
  cd -P -- "$dir" && pwd -P
}
if [[ -d "$TARGET" ]]; then
  if ! RESOLVED="$(physical_dir "$TARGET")"; then
    cannot_resolve "cannot enter $TARGET to scan it."
  fi
else
  resolve_path="$TARGET"
  hops=0
  while [[ -L "$resolve_path" ]]; do
    if [[ "$hops" -ge "$SYMLINK_HOP_LIMIT" ]]; then
      cannot_resolve "more than $SYMLINK_HOP_LIMIT symlinks to follow from $TARGET."
    fi
    hops=$((hops + 1))
    if ! link_value="$(readlink -- "$resolve_path")"; then
      cannot_resolve "cannot read the symlink $resolve_path."
    fi
    case "$link_value" in
      /*) resolve_path="$link_value" ;;
      *) resolve_path="$(dirname -- "$resolve_path")/$link_value" ;;
    esac
  done
  if ! resolve_dir="$(physical_dir "$(dirname -- "$resolve_path")")"; then
    cannot_resolve "cannot enter the directory of $TARGET to scan it."
  fi
  if [[ "$resolve_dir" == "/" ]]; then
    RESOLVED="/$(basename -- "$resolve_path")"
  else
    RESOLVED="$resolve_dir/$(basename -- "$resolve_path")"
  fi
fi
# Every $(...) above drops trailing newlines, so a name that ends in a newline
# (`link -> $'real\n'`, or a plain file `$'secret.txt\n'`) resolves to another
# path: a clean decoy, or a path that does not exist, on which gitleaks and
# trufflehog both report PASS. The decoy can also be a symlink to the real
# entry (`d -> $'d\n'`): it has the same inode, so `-ef` (which follows links)
# alone passes, yet trufflehog does not follow a symlinked target. The scan
# therefore fails closed unless the resolved path both names the same file as
# the argument and does not itself end in a symlink. A correct RESOLVED never
# ends in one: `pwd -P` is physical and the readlink loop stops at a non-link,
# in both the directory and the file branch. When both conditions hold, the
# last component of RESOLVED is the real entry, so no component that a later
# $(...) yields ends in a newline: the dirname / basename of a file target in
# run_gitleaks and the `cd ... && pwd` of the history scan in run_trufflehog
# are exact too. Do not change those captures, or this check, in isolation.
if [[ ! -e "$RESOLVED" || -L "$RESOLVED" || ! "$RESOLVED" -ef "$TARGET" ]]; then
  cannot_resolve "cannot resolve $TARGET to the path the scanners will read (does a name end in a newline?)."
fi

echo "== Secure AI Development Gate =="
echo "Secret scan target: $TARGET"
# The resolved path is shown only when the argument itself names a symlink
# (trailing slashes stripped, a bare / kept). A path such as `.`, or one that
# changes only because an ancestor is a symlink (macOS /var, /tmp), is still
# resolved but adds no line.
link_arg="$TARGET"
while [[ "$link_arg" == */ && "$link_arg" != "/" ]]; do
  link_arg="${link_arg%/}"
done
if [[ -L "$link_arg" ]]; then
  echo "Resolved target: $RESOLVED"
fi
echo
TARGET="$RESOLVED"

# Work files (scanner reports and an empty folder for gitleaks) live in one
# folder that is removed on exit.
WORK="$(cd "$(mktemp -d)" && pwd -P)"
trap 'rm -rf "$WORK"' EXIT

# GIT_DIR and the like, set for example while a Git hook runs, would make git
# read another repository than the target. Git itself lists these variables.
if command -v git >/dev/null 2>&1; then
  while IFS= read -r git_variable; do
    if [[ -n "$git_variable" ]]; then unset "$git_variable"; fi
  done < <(git rev-parse --local-env-vars)
fi

# History is scanned only when the target is the root of a repository with
# commits, or a bare repository: an AI given the repository can read deleted secrets with
# `git log -p`. `-e` also matches a worktree, whose .git is a file.
#   none  — not a repository root; scan files only
#   empty — repository without commits; nothing to scan
#   scan  — scan files and history
#   error — a repository that git cannot read; the scan is not complete
HISTORY="none"
if [[ -d "$TARGET" ]] && [[ -e "$TARGET/.git" \
  || ( -f "$TARGET/HEAD" && -d "$TARGET/objects" && -d "$TARGET/refs" ) ]]; then
  if ! command -v git >/dev/null 2>&1; then
    HISTORY="error"
  elif ! newest_commit="$(git -C "$TARGET" rev-list -n1 --all 2>/dev/null)"; then
    HISTORY="error"
  elif [[ -z "$newest_commit" ]]; then
    HISTORY="empty"
  else
    HISTORY="scan"
  fi
fi

# Folds one scan result into FOUND / FAILED. Arguments: finding (0/1), failed (0/1).
FOUND=0
FAILED=0
record() {
  if [[ "$1" -eq 1 ]]; then FOUND=1; fi
  if [[ "$2" -eq 1 ]]; then FAILED=1; fi
}

report_history_state() {
  case "$HISTORY" in
    empty)
      echo "NOTE: repository has no commits; history scan skipped."
      ;;
    error)
      echo "WARNING: $TARGET is a Git repository but git cannot read its history."
      record 0 1
      ;;
  esac
}

# A finding outranks an error: either one means the content is not cleared.
finish() {
  local scanner="$1"
  if [[ "$FOUND" -eq 1 ]]; then
    return "$EXIT_FINDING"
  fi
  if [[ "$FAILED" -eq 1 ]]; then
    echo "NOT VERIFIED: the $scanner scan did not complete."
    return "$EXIT_ERROR"
  fi
  echo "PASS: no secret findings detected by $scanner."
  return "$EXIT_OK"
}

# Writes every commit message and tag message, with the names and addresses that
# `git log` shows, to one file: the scanners read only the changes in a commit.
# A line in front of each message says where it comes from. It starts with "- ",
# so that a message ending in "token:" is not read as a key with that line as
# its value, and holds the random name of the work folder, so that a message
# cannot imitate it. The newlines at the top keep a message from placing an
# archive mark where a scanner looks for one, which would hide the whole file.
# A tag is written whole: Git takes any text after a signature mark for the
# signature, also when nobody signed.
write_messages() {
  local mark="- ${WORK##*/}"
  mkdir "$WORK/messages"
  if head -c "$RESCAN_PADDING" /dev/zero | tr '\0' '\n' >"$WORK/messages/messages.txt" \
    && git -C "$TARGET" log --all --no-color --no-patch --no-notes --no-show-signature --encoding=UTF-8 \
      --format="$mark commit %H%n%an <%ae>%n%cn <%ce>%n%B" >>"$WORK/messages/messages.txt" \
    && git -C "$TARGET" for-each-ref --format="%(if:equals=tag)%(objecttype)%(then)$mark tag %(objectname)%0a%(taggername) %(taggeremail)%0a%(contents)%(end)" \
      >>"$WORK/messages/messages.txt"; then
    return 0
  fi
  echo "WARNING (messages): the commit and tag messages could not be listed."
  record 0 1
  return 1
}

# Reads "<line> <rule>" pairs and names the commit or tag at each line.
# Argument: the word that the scanner uses for a rule.
messages_summary() {
  local rule line
  while read -r line rule; do
    echo "- $1=$rule $(awk -v mark="${WORK##*/}" -v line="$line" '
      $1 == "-" && $2 == mark { source = $3 "=" substr($4, 1, 12) }
      NR >= line { exit }
      END { print source }' "$WORK/messages/messages.txt") secret=[REDACTED]"
  done
}

# Argument: report path. In the report about padded copies, the original name
# is put back and the padding lines are taken off again.
gitleaks_summary() {
  local report="$1" padding=0 names=/dev/null
  if [[ "$report" == "$WORK/gitleaks-rescan.json" ]]; then
    padding="$RESCAN_PADDING"
    names="$WORK/rescan-names.json"
  fi
  if [[ "$report" == "$WORK/gitleaks-messages.json" ]] && command -v jq >/dev/null 2>&1; then
    jq -r '.[]? | "\(.StartLine) \(.RuleID)"' "$report" | messages_summary rule
  elif command -v jq >/dev/null 2>&1; then
    jq -r --argjson padding "$padding" --slurpfile names "$names" '
      .[]? |
      (if $padding > 0 then
        .File |= ($names[0][split("/")[0]] // .) | .StartLine -= $padding
      else . end) |
      "- rule=\(.RuleID // "unknown") file=\(.File // "unknown") line=\(.StartLine // "?")"
      + (if (.Commit // "") != "" then " commit=\(.Commit[0:12])" else "" end)
      + " secret=[REDACTED]"
    ' "$report" 2>/dev/null || \
      echo "- Potential secret detected. Raw secret value suppressed."
  else
    echo "- See gitleaks report. Secret values have not been printed."
  fi
}

# Runs one gitleaks scan. Arguments: label, report path, gitleaks arguments.
# The log goes to GITLEAKS_LOG, not to a file: a file inside the target would
# be scanned while the scan itself makes it grow. Lower levels can quote content,
# so only the higher levels are shown.
GITLEAKS_LOG=""
gitleaks_scan() {
  local label="$1" report="$2"
  shift 2
  set +e
  GITLEAKS_LOG="$(gitleaks "$@" --log-level trace --no-color --report-path "$report" 2>&1)"
  local rc=$?
  set -e
  printf '%s\n' "$GITLEAKS_LOG" | grep -E '^[^ ]+ (INF|WRN|ERR|FTL) ' >&2 || true
  # gitleaks exits 0 when the git command it runs fails; only the log tells. A
  # count that cannot be made is not a zero.
  local errors
  errors="$(printf '%s\n' "$GITLEAKS_LOG" | grep -cE '^[^ ]+ (ERR|FTL) ' || true)"
  if [[ "$rc" -eq 0 && "$errors" != 0 ]]; then
    echo "WARNING ($label): gitleaks reported an error; see the log above."
    record 0 1
    return
  fi
  case "$rc" in
    0)
      echo "PASS ($label): no secret findings."
      record 0 0
      ;;
    1)
      echo "BLOCKED ($label): potential secret(s) detected by gitleaks."
      echo
      echo "Finding summary:"
      gitleaks_summary "$report"
      record 1 0
      ;;
    *)
      echo "WARNING ($label): gitleaks failed with exit code $rc."
      record 0 1
      ;;
  esac
}

# gitleaks skips two kinds of files without reading them, so plain text in them
# passed: a file whose first bytes look like a document, a program or an archive
# ("%PDF", "{\rtf"), and a file whose name holds an archive extension anywhere
# ("notes.zip.txt"). It names both in its log. Each one is copied and the copies
# are scanned. Newlines in front of the content hide its first bytes; the
# deepest mark (a disc image) lies at byte 32769. A file that cannot be copied
# is not cleared. Here-strings are avoided: bash writes them to a temporary
# file, and with no room for it the list would be empty and read as a pass.
# Runs in the directory that was scanned. Argument: the gitleaks arguments.
RESCAN_PADDING=40000
SKIPPED_TYPE=' DBG skipping binary file '
SKIPPED_NAME=' skipping archive: '
rescan_skipped() {
  local line path name extension count=0
  mkdir "$WORK/rescan"
  printf '{' >"$WORK/rescan-names.json"
  while IFS= read -r line; do
    case "$line" in
      *"$SKIPPED_TYPE"*" path="* | *"$SKIPPED_NAME"*" path="*) path="${line#* path=}" ;;
      *) continue ;;
    esac
    # A name with a space or a non-ASCII character is printed in quotes. One
    # with a control character or a quote is also escaped; it is not decoded.
    if [[ "$path" == \"*\" ]]; then
      path="${path#\"}"
      path="${path%\"}"
    fi
    path="${path#./}"
    count=$((count + 1))
    # The copy gets a name without an archive extension. Some rules apply only
    # to one kind of file, so the names they look for are kept.
    name="${path##*/}"
    extension="$(printf '%s' "${name##*.}" | tr '[:upper:]' '[:lower:]')"
    case "$extension" in
      php | tf | hcl | yml | yaml | p12 | pfx) name="content.$extension" ;;
      config) name="nuget.config" ;;
      *) name="content" ;;
    esac
    if [[ "$path" == *\\* || ! -f "./$path" ]] \
      || ! mkdir "$WORK/rescan/$count" \
      || ! { head -c "$RESCAN_PADDING" /dev/zero | tr '\0' '\n' && cat -- "./$path"; } >"$WORK/rescan/$count/$name"; then
      echo "WARNING: gitleaks skipped this file and it could not be scanned another way: $path"
      record 0 1
    else
      printf '"%s":"%s",' "$count" "$path" >>"$WORK/rescan-names.json" || true
    fi
  done < <(printf '%s\n' "$GITLEAKS_LOG")
  if [[ "$count" -eq 0 ]]; then
    return
  fi
  printf '"":""}' >>"$WORK/rescan-names.json" || true
  echo "NOTE: gitleaks skipped $count file(s) by type or archive name; scanning padded copies of them."
  cd -- "$WORK/rescan"
  gitleaks_scan "skipped files" "$WORK/gitleaks-rescan.json" dir . "$@"
  if [[ "$GITLEAKS_LOG" == *"$SKIPPED_TYPE"* || "$GITLEAKS_LOG" == *"$SKIPPED_NAME"* ]]; then
    echo "WARNING: gitleaks skipped a padded copy too."
    record 0 1
  fi
}

# True when this gitleaks names the files it skips (8.27.0 or later).
# Asked by a trial run, because a self-built gitleaks prints no version.
reports_skipped_files() {
  local log
  mkdir "$WORK/probe"
  printf '%%PDF-1.4\n' >"$WORK/probe/probe.txt"
  printf 'x\n' >"$WORK/probe/probe.zip.txt"
  log="$(cd "$WORK/probe" && env -u GITLEAKS_CONFIG -u GITLEAKS_CONFIG_TOML \
    gitleaks dir . --no-banner --no-color --log-level trace --ignore-gitleaks-allow 2>&1 || true)"
  [[ "$log" == *"$SKIPPED_TYPE"* && "$log" == *"$SKIPPED_NAME"* ]]
}

# How gitleaks calls `git log`. Without these options the settings of the user or
# the repository change the output, and gitleaks then finds nothing in it
# (color.ui, log.showRoot, diff.orderFile, textconv). A merge is compared with
# its first parent: whatever it takes from another parent is scanned in the
# commit that brought it. --text covers files that Git treats as binary, and
# --no-renames files moved out of a path that is not scanned. A Git
# older than 2.31 does not know --diff-merges; its error makes the result
# incomplete.
HISTORY_OPTIONS="--full-history --all --root --no-color --no-ext-diff --no-textconv --text --no-renames"
HISTORY_OPTIONS+=" --diff-merges=first-parent -O/dev/null --pretty=medium --date=default --no-show-signature"
HISTORY_OPTIONS+=" --src-prefix=a/ --dst-prefix=b/ --no-relative --submodule=short"

run_gitleaks() {
  echo "[scanner] gitleaks"

  # The target must not choose the rules. Without --config, gitleaks loads the
  # target's own .gitleaks.toml, whose allowlist can hide every finding, so
  # --config points at a rules file bundled next to this script. It is a copy
  # of the gitleaks default rules, not `[extend] useDefault = true`: extending
  # the default adds its global allowlist, which skips files by type (.svg,
  # .png, fonts, office files, ...) and by name, so a secret inside one passed.
  # The bundled copy has those entries removed (see its header). A config the
  # user set through GITLEAKS_CONFIG or GITLEAKS_CONFIG_TOML is the user's
  # choice and is kept; the bundled file is then not needed.
  # --ignore-gitleaks-allow likewise stops `gitleaks:allow` comments in the
  # target from hiding lines. gitleaks also reads a .gitleaksignore from the
  # directory the script runs in (the default of --gitleaks-ignore-path is
  # "."), so running from a repository root on a subdirectory would apply that
  # repository's ignore list; an empty folder turns that off.
  # The files scan runs from inside the target and scans "." (or the file's
  # basename), because the bundled rules still skip paths such as
  # node_modules/ and vendor/ by pattern, and gitleaks matches them against the
  # path it is given: scanning an absolute path would skip a target that merely
  # sits under a node_modules directory. The script's own work files use
  # absolute paths, so the change of directory does not affect them; findings
  # show paths relative to the target.
  # For the same reason a relative GITLEAKS_CONFIG path is made absolute here,
  # against the caller's directory: resolved later it would point into the
  # target, which could then supply the rules. GITLEAKS_CONFIG_TOML holds
  # config text, not a path, and is left alone.
  if [[ -n "${GITLEAKS_CONFIG:-}" && "$GITLEAKS_CONFIG" != /* ]]; then
    export GITLEAKS_CONFIG="$PWD/$GITLEAKS_CONFIG"
  fi
  mkdir "$WORK/no-gitleaksignore"
  local args=(--no-banner --redact --ignore-gitleaks-allow --report-format json
    --gitleaks-ignore-path "$WORK/no-gitleaksignore")
  if [[ -z "${GITLEAKS_CONFIG:-}" && -z "${GITLEAKS_CONFIG_TOML:-}" ]]; then
    local script_dir rules
    script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
    rules="$script_dir/gitleaks-rules.toml"
    if [[ ! -f "$rules" || ! -r "$rules" ]]; then
      echo "ERROR: the bundled gitleaks rules file is missing or unreadable: $rules"
      echo "NOT VERIFIED: the gitleaks scan did not run."
      return "$EXIT_ERROR"
    fi
    args+=(--config "$rules")
  fi

  # An older gitleaks skips files without a word, so its pass would not
  # say what was left out. (Before 8.18.1 it also has no
  # --ignore-gitleaks-allow, and 8.0.0-8.0.4 exit 0 on an unknown flag without
  # scanning.) None of them runs on the target.
  if ! reports_skipped_files; then
    echo "ERROR: this gitleaks does not report the files it skips; it needs version 8.27.0 or later."
    echo "Upgrade gitleaks, for example: brew upgrade gitleaks"
    echo "NOT VERIFIED: the gitleaks scan did not run."
    return "$EXIT_ERROR"
  fi

  # Scan from inside the target: its directory, or the parent of a single file.
  local scan_dir scan_path
  if [[ -d "$TARGET" ]]; then
    scan_dir="$TARGET"
    scan_path="."
  else
    scan_dir="$(dirname -- "$TARGET")"
    # ./ keeps a basename that starts with "-" from being read as a flag.
    scan_path="./$(basename -- "$TARGET")"
  fi
  # pushd, not a subshell: gitleaks_scan records its result in FOUND / FAILED.
  # The target was already entered once while it was resolved, so this guard
  # is defence in depth against a directory changed since then.
  if ! pushd -- "$scan_dir" >/dev/null; then
    echo "ERROR: cannot enter $scan_dir to scan it."
    echo "NOT VERIFIED: the gitleaks scan did not run."
    return "$EXIT_ERROR"
  fi
  gitleaks_scan "files" "$WORK/gitleaks-files.json" dir "$scan_path" "${args[@]}"
  rescan_skipped "${args[@]}"
  popd >/dev/null

  if [[ "$HISTORY" == "scan" ]]; then
    gitleaks_scan "history" "$WORK/gitleaks-history.json" git "$TARGET" "${args[@]}" --log-opts "$HISTORY_OPTIONS"
    if write_messages; then
      pushd -- "$WORK/messages" >/dev/null
      gitleaks_scan "messages" "$WORK/gitleaks-messages.json" dir . "${args[@]}"
      if [[ "$GITLEAKS_LOG" == *"$SKIPPED_TYPE"* || "$GITLEAKS_LOG" == *"$SKIPPED_NAME"* ]]; then
        echo "WARNING (messages): gitleaks skipped the commit and tag messages."
        record 0 1
      fi
      popd >/dev/null
    fi
  fi
  report_history_state

  # gitleaks always applies the fingerprints in <target>/.gitleaksignore, even
  # with --gitleaks-ignore-path, so the target could hide its own findings.
  if [[ -d "$TARGET" && -e "$TARGET/.gitleaksignore" ]]; then
    echo "NEEDS_REVIEW: $TARGET/.gitleaksignore can hide gitleaks findings; review it before exposing this content."
    record 1 0
  fi

  finish gitleaks
}

trufflehog_summary() {
  local output="$1"
  if [[ "$output" == "$WORK/trufflehog-messages.jsonl" ]] && command -v jq >/dev/null 2>&1; then
    jq -r '"\(.SourceMetadata.Data.Filesystem.line // 0) \(.DetectorName)"' "$output" | messages_summary detector
  elif command -v jq >/dev/null 2>&1; then
    jq -r '
      "- detector=\(.DetectorName // "unknown") file=\(.SourceMetadata.Data.Filesystem.file // .SourceMetadata.Data.Git.file // "unknown")"
      + (if (.SourceMetadata.Data.Git.commit // "") != "" then " commit=\(.SourceMetadata.Data.Git.commit[0:12])" else "" end)
      + " secret=[REDACTED]"
    ' "$output" 2>/dev/null || \
      echo "- Potential secret detected. Raw secret value suppressed."
  else
    echo "- Potential secret detected. Raw secret value suppressed."
  fi
}

# Runs one trufflehog scan. Arguments: label, output path, trufflehog arguments.
# --no-verification keeps candidate secrets on this machine: verification
# would send each one to its provider's API. --no-ignore-tag stops
# `trufflehog:ignore` comments in the target from hiding lines.
trufflehog_scan() {
  local label="$1" output="$2"
  shift 2
  set +e
  trufflehog "$@" --json --no-update --no-verification --no-ignore-tag >"$output" 2>/dev/null
  local rc=$?
  set -e
  if [[ -s "$output" ]]; then
    echo "BLOCKED ($label): potential secret(s) detected by trufflehog."
    echo
    echo "Finding summary:"
    trufflehog_summary "$output"
    record 1 0
  elif [[ "$rc" -ne 0 ]]; then
    echo "WARNING ($label): trufflehog exited with code $rc."
    record 0 1
  else
    echo "PASS ($label): no secret findings."
    record 0 0
  fi
}

run_trufflehog() {
  echo "[scanner] trufflehog"

  # --no-ignore-tag exists from trufflehog 3.97.5. An older trufflehog lets a
  # `trufflehog:ignore` comment hide a line and cannot turn that off, so it
  # cannot clear content. Scanning without the flag would bring that hole
  # back, and its unknown-flag error would go to the discarded stderr, so the
  # version is checked here and reported.
  local help
  help="$(trufflehog --help 2>&1 || true)"
  if ! grep -q -- 'no-ignore-tag' <<<"$help"; then
    echo "ERROR: this trufflehog cannot ignore trufflehog:ignore comments; it needs version 3.97.5 or later."
    echo "Upgrade trufflehog, or install gitleaks 8.27.0 or later."
    echo "NOT VERIFIED: the trufflehog scan did not run."
    return "$EXIT_ERROR"
  fi

  trufflehog_scan "files" "$WORK/trufflehog-files.jsonl" filesystem "$TARGET"

  if [[ "$HISTORY" == "scan" ]]; then
    local repo
    repo="$(cd "$TARGET" && pwd)"
    if [[ -e "$TARGET/.git" ]]; then
      trufflehog_scan "history" "$WORK/trufflehog-history.jsonl" git "file://$repo"
    else
      trufflehog_scan "history" "$WORK/trufflehog-history.jsonl" git "file://$repo" --bare
    fi
    if write_messages; then
      trufflehog_scan "messages" "$WORK/trufflehog-messages.jsonl" filesystem "$WORK/messages"
    fi
  fi
  report_history_state
  echo "NOTE: trufflehog does not say which files it skips. Text that starts like a PDF, an image, a"
  echo "program or an archive is not scanned. gitleaks 8.27.0 or later covers these files."

  finish trufflehog
}

run_fallback_scan() {
  echo "[scanner] fallback pattern scan"
  echo "WARNING: no approved secret scanner found."
  echo "This fallback detects common credential patterns only."
  echo

  local findings
  findings="$(mktemp)"

  local grep_cmd

  if command -v rg >/dev/null 2>&1; then
    grep_cmd="rg"
  elif command -v grep >/dev/null 2>&1; then
    grep_cmd="grep"
  else
    echo "ERROR: neither rg nor grep is available."
    rm -f "$findings"
    return "$EXIT_ERROR"
  fi

  # A directory target is scanned from inside, as ".": the --exclude-dir and
  # --glob entries below also match the directory named on the command line,
  # so a target whose real name is build, vendor, dist, node_modules or .git
  # would otherwise be skipped whole and pass. A file target is scanned as is.
  local scan_path="$TARGET" entered=0
  if [[ -d "$TARGET" ]]; then
    if ! pushd -- "$TARGET" >/dev/null; then
      echo "ERROR: cannot enter $TARGET to scan it."
      echo "NOT VERIFIED: the fallback scan did not run."
      rm -f "$findings"
      return "$EXIT_ERROR"
    fi
    entered=1
    scan_path="."
  fi

PATTERN='(-----BEGIN[[:space:]]+(RSA|EC|OPENSSH|DSA|PGP)[[:space:]]+PRIVATE[[:space:]]+KEY-----|AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|gh[pousr]_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,}|xox[baprs]-[0-9A-Za-z-]{10,}|sk-[0-9A-Za-z_-]{20,}|Bearer[[:space:]]+[0-9A-Za-z._~+/-]{20,}|(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|client[_-]?secret)[[:space:]]*[:=][[:space:]]*["'\'']?[0-9A-Za-z._~+/@$%^&*(){}:;,-]{8,})'

  if [[ "$grep_cmd" == "rg" ]]; then
    set +e
    rg \
      --hidden \
      --with-filename \
      --line-number \
      --no-heading \
      --glob '!.git/**' \
      --glob '!node_modules/**' \
      --glob '!vendor/**' \
      --glob '!dist/**' \
      --glob '!build/**' \
      --glob '!*.lock' \
      -e "$PATTERN" \
      "$scan_path" \
      >"$findings"
    local rc=$?
    set -e
    if [[ "$entered" -eq 1 ]]; then
      popd >/dev/null
    fi

    if [[ "$rc" -gt 1 ]]; then
      echo "ERROR: fallback scan failed."
      rm -f "$findings"
      return "$EXIT_ERROR"
    fi
  else
    set +e
    grep \
      -RInE \
      -H \
      --exclude-dir=.git \
      --exclude-dir=node_modules \
      --exclude-dir=vendor \
      --exclude-dir=dist \
      --exclude-dir=build \
      "$PATTERN" \
      "$scan_path" \
      >"$findings"
    local rc=$?
    set -e
    if [[ "$entered" -eq 1 ]]; then
      popd >/dev/null
    fi

    if [[ "$rc" -gt 1 ]]; then
      echo "ERROR: fallback scan failed."
      rm -f "$findings"
      return "$EXIT_ERROR"
    fi
  fi

  # Each finding line is PATH:LINE:CONTENT, and only the first two fields are
  # printed. rg and GNU grep leave PATH out when given a single file, which
  # would make CONTENT the second field and print the secret, so the file
  # name is forced on (rg --with-filename, grep -H).
  if [[ -s "$findings" ]]; then
    echo "NEEDS_REVIEW: credential-like patterns detected."
    echo

    awk -F: '
      {
        if (NF >= 2) {
          print "- " $1 ":" $2 " potential credential-like content [REDACTED]"
        } else {
          print "- potential credential-like content [REDACTED]"
        }
      }
    ' "$findings" | sort -u

    rm -f "$findings"
    return "$EXIT_FINDING"
  fi

  rm -f "$findings"

  echo "PASS: no common secret patterns detected."
  echo "NOTE: this was a fallback scan, not a full secret scanner."
  if [[ "$HISTORY" == "scan" ]]; then
    echo "NOTE: the fallback scan does not read git history."
  fi
  return "$EXIT_OK"
}

if command -v gitleaks >/dev/null 2>&1; then
  run_gitleaks
  exit $?
fi

if command -v trufflehog >/dev/null 2>&1; then
  run_trufflehog
  exit $?
fi

run_fallback_scan
exit $?

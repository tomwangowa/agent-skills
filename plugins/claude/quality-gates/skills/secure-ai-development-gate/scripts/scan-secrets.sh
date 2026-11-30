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

echo "== Secure AI Development Gate =="
echo "Secret scan target: $TARGET"
echo

# Work files (scanner reports and an empty folder for gitleaks) live in one
# folder that is removed on exit.
WORK="$(cd "$(mktemp -d)" && pwd -P)"
trap 'rm -rf "$WORK"' EXIT

# History is scanned only when the target is the root of a repository with
# commits: an AI given the repository can read deleted secrets with
# `git log -p`. `-e` also matches a worktree, whose .git is a file.
#   none  — not a repository root; scan files only
#   empty — repository without commits; nothing to scan
#   scan  — scan files and history
#   error — .git exists but git cannot read it; the scan is not complete
HISTORY="none"
if [[ -d "$TARGET" && -e "$TARGET/.git" ]]; then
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
      echo "WARNING: $TARGET/.git exists but git cannot read its history."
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

gitleaks_summary() {
  local report="$1"
  if command -v jq >/dev/null 2>&1; then
    jq -r '
      .[]? |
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
gitleaks_scan() {
  local label="$1" report="$2"
  shift 2
  set +e
  gitleaks "$@" --report-path "$report"
  local rc=$?
  set -e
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

  # `gitleaks dir` and `gitleaks git` exist from 8.19; older versions use
  # `detect --no-git` for files and `detect` for history.
  # The help text is captured first: piping it into `grep -q` under pipefail
  # fails at random when grep exits before gitleaks has finished writing.
  local help modern=0
  help="$(gitleaks --help 2>&1 || true)"

  # --ignore-gitleaks-allow exists from gitleaks 8.18.1. An older gitleaks
  # lets a `gitleaks:allow` comment hide a line, and 8.0.0-8.0.4 exit 0 on an
  # unknown flag without scanning, which would read as a pass. The version is
  # checked here so none of them runs.
  if ! grep -q -- 'ignore-gitleaks-allow' <<<"$help"; then
    echo "ERROR: this gitleaks cannot ignore gitleaks:allow comments; it needs version 8.18.1 or later."
    echo "Upgrade gitleaks, or remove it so that trufflehog 3.97.5 or later is used."
    echo "NOT VERIFIED: the gitleaks scan did not run."
    return "$EXIT_ERROR"
  fi

  if grep -qE '^[[:space:]]+dir[[:space:]]' <<<"$help"; then
    modern=1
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
  if ! pushd -- "$scan_dir" >/dev/null; then
    echo "ERROR: cannot enter $scan_dir to scan it."
    echo "NOT VERIFIED: the gitleaks scan did not run."
    return "$EXIT_ERROR"
  fi
  if [[ "$modern" -eq 1 ]]; then
    gitleaks_scan "files" "$WORK/gitleaks-files.json" dir "$scan_path" "${args[@]}"
  else
    gitleaks_scan "files" "$WORK/gitleaks-files.json" detect --no-git --source "$scan_path" "${args[@]}"
  fi
  popd >/dev/null

  if [[ "$HISTORY" == "scan" ]]; then
    if [[ "$modern" -eq 1 ]]; then
      gitleaks_scan "history" "$WORK/gitleaks-history.json" git "$TARGET" "${args[@]}"
    else
      gitleaks_scan "history" "$WORK/gitleaks-history.json" detect --source "$TARGET" "${args[@]}"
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
  if command -v jq >/dev/null 2>&1; then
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
    echo "Upgrade trufflehog, or install gitleaks 8.18.1 or later."
    echo "NOT VERIFIED: the trufflehog scan did not run."
    return "$EXIT_ERROR"
  fi

  trufflehog_scan "files" "$WORK/trufflehog-files.jsonl" filesystem "$TARGET"

  if [[ "$HISTORY" == "scan" ]]; then
    local repo
    repo="$(cd "$TARGET" && pwd)"
    trufflehog_scan "history" "$WORK/trufflehog-history.jsonl" git "file://$repo"
  fi
  report_history_state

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

PATTERN='(-----BEGIN[[:space:]]+(RSA|EC|OPENSSH|DSA|PGP)[[:space:]]+PRIVATE[[:space:]]+KEY-----|AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|gh[pousr]_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,}|xox[baprs]-[0-9A-Za-z-]{10,}|sk-[0-9A-Za-z_-]{20,}|Bearer[[:space:]]+[0-9A-Za-z._~+/-]{20,}|(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|client[_-]?secret)[[:space:]]*[:=][[:space:]]*["'\'']?[0-9A-Za-z._~+/@$%^&*(){}:;,-]{8,})'

  if [[ "$grep_cmd" == "rg" ]]; then
    set +e
    rg \
      --hidden \
      --line-number \
      --no-heading \
      --glob '!.git/**' \
      --glob '!node_modules/**' \
      --glob '!vendor/**' \
      --glob '!dist/**' \
      --glob '!build/**' \
      --glob '!*.lock' \
      -e "$PATTERN" \
      "$TARGET" \
      >"$findings"
    local rc=$?
    set -e

    if [[ "$rc" -gt 1 ]]; then
      echo "ERROR: fallback scan failed."
      rm -f "$findings"
      return "$EXIT_ERROR"
    fi
  else
    set +e
    grep \
      -RInE \
      --exclude-dir=.git \
      --exclude-dir=node_modules \
      --exclude-dir=vendor \
      --exclude-dir=dist \
      --exclude-dir=build \
      "$PATTERN" \
      "$TARGET" \
      >"$findings"
    local rc=$?
    set -e

    if [[ "$rc" -gt 1 ]]; then
      echo "ERROR: fallback scan failed."
      rm -f "$findings"
      return "$EXIT_ERROR"
    fi
  fi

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

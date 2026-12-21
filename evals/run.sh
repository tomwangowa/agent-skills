#!/usr/bin/env bash
# Run an eval suite against a built plugin.
# `claude plugin eval` reads cases only from inside the plugin folder, and the
# plugin folders under plugins/ are generated, so the cases live in evals/ and
# this script copies plugin + cases into a scratch folder for each run.
#
# Usage: evals/run.sh <suite> <plugin-dir> <output-dir> [claude plugin eval options...]
# Example: evals/run.sh quality-gates plugins/claude/quality-gates /tmp/qg-baseline \
#            --model claude-opus-5-5 --runs 3 --allow-tools Bash --no-publish --max-cost-usd 30
# Refuses to start without --max-cost-usd <usd> and without --no-publish or
# --publish-report. Exit code 64 means the runner refused; other codes come
# from `claude plugin eval` (2 there means a cost ceiling was hit).
set -euo pipefail

if [ $# -lt 3 ]; then
    sed -n '2,12p' "$0" >&2
    exit 64
fi

suite="$1"; plugin="$2"; out="$3"; shift 3
here="$(cd "$(dirname "$0")" && pwd)"
refuse() { echo "error: $*" >&2; exit 64; }
[ -d "$here/$suite" ] || refuse "no suite at evals/$suite"
[ -f "$plugin/.claude-plugin/plugin.json" ] || refuse "$plugin is not a plugin folder"
[ -e "$out" ] && refuse "$out already exists; pick a new output folder"

# Read the options as separate arguments, in both `--flag value` and
# `--flag=value` forms, so a flag inside another option's value does not count.
cost=""; publish=""; prev=""
for arg in "$@"; do
    case "$prev" in --max-cost-usd) cost="$arg" ;; esac
    case "$arg" in
        --max-cost-usd=*) cost="${arg#*=}" ;;
        --no-publish|--publish-report) publish="$arg" ;;
    esac
    prev="$arg"
done
case "$cost" in
    ''|.|*[!0-9.]*|*.*.*) refuse "pass --max-cost-usd <usd>; every run is billed to your account" ;;
esac
[ -n "$publish" ] || refuse "pass --no-publish, or --publish-report to upload the report to claude.ai"

mkdir -p "$out"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cp -R "$plugin" "$work/plugin"
rm -rf "$work/plugin/evals"
cp -R "$here/$suite" "$work/plugin/evals"

# Record what was measured so a later comparison can use the same conditions.
{
    echo "suite: $suite"
    echo "plugin: $plugin"
    echo "plugin_version: $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$plugin/.claude-plugin/plugin.json")"
    echo "plugin_commit: $(git -C "$plugin" rev-parse HEAD 2>/dev/null || echo unknown)"
    echo "plugin_dirty: $([ -z "$(git -C "$plugin" status --porcelain -- . 2>/dev/null)" ] && echo no || echo yes)"
    echo "cases_commit: $(git -C "$here" rev-parse HEAD 2>/dev/null || echo unknown)"
    echo "cases_dirty: $([ -z "$(git -C "$here" status --porcelain -- . 2>/dev/null)" ] && echo no || echo yes)"
    echo "claude: $(claude --version 2>/dev/null || echo unknown)"
    echo "args: $*"
} > "$out/conditions.txt"

claude plugin eval "$work/plugin" --trust-plugin --scaffold \
    --output-dir "$out" --report "$out/report.html" "$@"

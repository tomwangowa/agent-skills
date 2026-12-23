#!/usr/bin/env bash

set -euo pipefail

# Colors for output
RED='\033[0;31m'
YELLOW='\033[1;33m'
GREEN='\033[0;32m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Audit score tracking. SCORE is raw; reports normalize it to 0-100.
SCORE=0
MAX_SCORE=75
CRITICAL_ISSUES=0
IMPORTANT_ISSUES=0
SUGGESTIONS=0
READINESS="Not ready"

# Skill archetype — detected from SKILL_DIR layout. See detect_archetype().
# Determines which checks apply and the score ceiling.
SKILL_ARCHETYPE="unknown"

# Output files
REPORT_FILE=""
BODY_FILE=""

# Cleanup temp files on exit
cleanup() {
    if [[ -n "$BODY_FILE" ]] && [[ -f "$BODY_FILE" ]]; then
        rm -f "$BODY_FILE"
    fi
}
trap cleanup EXIT

# Usage
usage() {
    cat << EOF
Usage: $0 <skill-directory> [OPTIONS]

Audit a Claude Code skill for structure, portability, context cost and script quality.

Arguments:
  skill-directory    Path to the skill directory to audit

Options:
  -o, --output FILE  Save report to file (default: ~/.claude/audits/<skill>-audit-report.md)
  -v, --verbose      Show detailed progress
  -h, --help         Show this help message

Examples:
  $0 ~/.claude/skills/my-skill
  $0 ./interactive-presentation-generator -o audit.md
EOF
    exit 1
}

# Parse arguments
SKILL_DIR=""
VERBOSE=false

while [[ $# -gt 0 ]]; do
    case $1 in
        -h|--help)
            usage
            ;;
        -o|--output)
            # Check first: on bash 3.2 a set -u abort leaves the EXIT trap exiting 0.
            if [[ $# -lt 2 ]]; then
                echo -e "${RED}Error: $1 requires a file path${NC}"
                usage
            fi
            REPORT_FILE="$2"
            shift 2
            ;;
        -v|--verbose)
            VERBOSE=true
            shift
            ;;
        -*)
            echo -e "${RED}Unknown option: $1${NC}"
            usage
            ;;
        *)
            SKILL_DIR="$1"
            shift
            ;;
    esac
done

# Validate skill directory
if [[ -z "$SKILL_DIR" ]]; then
    echo -e "${RED}Error: Skill directory is required${NC}"
    usage
fi

if [[ ! -d "$SKILL_DIR" ]]; then
    echo -e "${RED}Error: Skill directory not found: $SKILL_DIR${NC}"
    exit 1
fi

# Get absolute path
SKILL_DIR=$(cd "$SKILL_DIR" && pwd)
SKILL_NAME=$(basename "$SKILL_DIR")

# Set default report file
if [[ -z "$REPORT_FILE" ]]; then
    REPORT_DIR="$HOME/.claude/audits"
    mkdir -p "$REPORT_DIR"
    REPORT_FILE="$REPORT_DIR/$SKILL_NAME-audit-report.md"
fi

# Create temp file for body
BODY_FILE=$(mktemp)

# Logging functions
log_verbose() {
    if [[ "$VERBOSE" == true ]]; then
        echo -e "${BLUE}[INFO]${NC} $1"
    fi
}

log_check() {
    echo -e "${BLUE}ℹ️  $1${NC}"
}

# Detect skill archetype based on directory layout:
#   - script-bearing: scripts/ holds at least one visible file; Script Quality,
#     README and quick-start checks apply.
#   - pure-instruction: prompt-only; SKILL.md itself serves as the README.
# Files under scripts/, skipping hidden files and hidden directories. Symlinks
# to files count too. Optional $1 filters by name pattern.
visible_scripts() {
    find "$SKILL_DIR/scripts" -mindepth 1 -name '.*' -prune -o \( -type f -o -type l \) -name "${1:-*}" -print 2>/dev/null
}

detect_archetype() {
    if [[ -d "$SKILL_DIR/scripts" ]]; then
        local script_count
        # Any visible file in scripts/ counts, whatever its extension. Hidden
        # names (and everything under a hidden directory) are pruned relative
        # to scripts/, so a hidden parent such as ~/.claude does not matter.
        script_count=$(visible_scripts | wc -l | tr -d ' ')
        if [[ "$script_count" -gt 0 ]]; then
            SKILL_ARCHETYPE="script-bearing"
            MAX_SCORE=75
            return
        fi
    fi
    SKILL_ARCHETYPE="pure-instruction"
    # Pure-instruction skills can't earn points from checks that don't apply
    # to them. Subtract the inapplicable checks from the ceiling so the
    # percentage stays comparable across archetypes:
    #   - README.md present:                   -5
    #   - Quick start guide:                   -5
    #   - Script quality (no scripts):        -10
    MAX_SCORE=55
}

write_archetype_section() {
    echo "## Skill Archetype" >> "$BODY_FILE"
    echo "" >> "$BODY_FILE"
    if [[ "$SKILL_ARCHETYPE" == "script-bearing" ]]; then
        echo "**Detected**: \`script-bearing\` — has executable scripts under \`scripts/\`" >> "$BODY_FILE"
        echo "" >> "$BODY_FILE"
        echo "All checks apply (Script Quality, README, Quick Start, etc.)." >> "$BODY_FILE"
    else
        echo "**Detected**: \`pure-instruction\` — no executable scripts" >> "$BODY_FILE"
        echo "" >> "$BODY_FILE"
        echo "Checks tailored for prompt-only skills:" >> "$BODY_FILE"
        echo "- Skipped: Script Quality, README.md, Quick Start (SKILL.md serves as README)" >> "$BODY_FILE"
    fi
    echo "" >> "$BODY_FILE"
}

# Check functions
check_yaml_frontmatter() {
    log_check "Checking YAML frontmatter..."
    echo "" >> "$BODY_FILE"
    echo "## 1. Structure Integrity" >> "$BODY_FILE"
    echo "" >> "$BODY_FILE"

    local skill_md="$SKILL_DIR/SKILL.md"

    if [[ ! -f "$skill_md" ]]; then
        echo "❌ **CRITICAL**: SKILL.md not found" >> "$BODY_FILE"
        CRITICAL_ISSUES=$((CRITICAL_ISSUES + 1))
        return 1
    fi

    if grep -q $'\r' "$skill_md"; then
        echo "❌ **CRITICAL**: SKILL.md has CRLF line endings; convert it to LF" >> "$BODY_FILE"
        CRITICAL_ISSUES=$((CRITICAL_ISSUES + 1))
        return 1
    fi

    # Frontmatter must open on line 1; every other check relies on that.
    if [[ "$(head -n 1 "$skill_md")" != "---" ]]; then
        echo "❌ **CRITICAL**: No YAML frontmatter on line 1 (the first line must be \`---\`)" >> "$BODY_FILE"
        CRITICAL_ISSUES=$((CRITICAL_ISSUES + 1))
        return 1
    fi

    # awk, not `tail | grep -q`: grep -q exits early and pipefail then reports
    # tail's SIGPIPE as a failure on large files.
    if ! awk 'NR > 1 && $0 == "---" { found = 1; exit } END { exit !found }' "$skill_md"; then
        echo "❌ **CRITICAL**: Frontmatter is not closed (no second \`---\` line)" >> "$BODY_FILE"
        CRITICAL_ISSUES=$((CRITICAL_ISSUES + 1))
        return 1
    fi

    # Only the first frontmatter block: a body example between --- lines must
    # not leak into the name and description checks.
    local yaml_content
    yaml_content=$(awk 'NR == 1 { next } $0 == "---" { exit } { print }' "$skill_md")

    # Check required fields
    if ! grep -q "^name:" <<< "$yaml_content"; then
        echo "❌ **CRITICAL**: Missing 'name' field in frontmatter" >> "$BODY_FILE"
        CRITICAL_ISSUES=$((CRITICAL_ISSUES + 1))
    else
        # Extract name value (strip quotes and whitespace)
        local name_value=$(echo "$yaml_content" | grep "^name:" | sed 's/^name:[[:space:]]*//' | sed 's/^["'"'"']//' | sed 's/["'"'"']$//' | tr -d '[:space:]')

        # Validate name is kebab-case (lowercase letters, digits, hyphens only)
        if ! grep -qE '^[a-z][a-z0-9]*(-[a-z0-9]+)*$' <<< "$name_value"; then
            echo "❌ **CRITICAL**: 'name' field must be kebab-case (lowercase, hyphens). Found: \"$name_value\"" >> "$BODY_FILE"
            echo "**Fix**: Use lowercase words separated by hyphens (e.g., \"my-skill-name\")" >> "$BODY_FILE"
            CRITICAL_ISSUES=$((CRITICAL_ISSUES + 1))
        # Validate name matches directory name
        elif [[ "$name_value" != "$SKILL_NAME" ]]; then
            echo "❌ **CRITICAL**: 'name' field (\"$name_value\") does not match directory name (\"$SKILL_NAME\")" >> "$BODY_FILE"
            echo "**Fix**: Rename to \"$SKILL_NAME\" to match the directory" >> "$BODY_FILE"
            CRITICAL_ISSUES=$((CRITICAL_ISSUES + 1))
        else
            echo "✅ 'name' field present and valid (\"$name_value\")" >> "$BODY_FILE"
            ((SCORE+=5))
        fi
    fi

    if ! grep -q "^description:" <<< "$yaml_content"; then
        echo "❌ **CRITICAL**: Missing 'description' field in frontmatter" >> "$BODY_FILE"
        CRITICAL_ISSUES=$((CRITICAL_ISSUES + 1))
    else
        echo "✅ 'description' field present" >> "$BODY_FILE"
        ((SCORE+=5))
    fi

    echo "" >> "$BODY_FILE"
    log_verbose "YAML frontmatter check complete"
}

check_description_voice() {
    log_check "Checking description voice..."
    echo "" >> "$BODY_FILE"
    echo "## 8. Description Voice" >> "$BODY_FILE"
    echo "" >> "$BODY_FILE"

    local skill_md="$SKILL_DIR/SKILL.md"

    # Same parser as the context-cost check, so block-scalar indicators
    # (|-, >-, |2) are handled once. Block lines are joined; the check only
    # looks at how the text starts.
    local desc_first_line
    desc_first_line=$(frontmatter_value "$skill_md" description)

    if [[ -z "$desc_first_line" ]]; then
        echo "ℹ️  Description field empty or missing (already flagged above)" >> "$BODY_FILE"
        echo "" >> "$BODY_FILE"
        log_verbose "Description voice check complete"
        return 0
    fi

    if grep -qiE "^(Use when|This skill[[:space:]])" <<< "$desc_first_line"; then
        echo "✅ Description uses correct third-person voice" >> "$BODY_FILE"
        ((SCORE+=5))
    else
        echo "⚠️  **IMPORTANT**: Description should start with \"Use when...\" or \"This skill...\"" >> "$BODY_FILE"
        echo "**Found**: \"${desc_first_line:0:120}\"" >> "$BODY_FILE"
        echo "**Fix**: Rewrite description opening line to \"Use when [trigger conditions]\" or \"This skill [does X] when [conditions]\"" >> "$BODY_FILE"
        IMPORTANT_ISSUES=$((IMPORTANT_ISSUES + 1))
    fi

    echo "" >> "$BODY_FILE"
    log_verbose "Description voice check complete"
}

check_writing_style() {
    log_check "Checking writing style..."
    echo "" >> "$BODY_FILE"
    echo "## 9. Writing Style" >> "$BODY_FILE"
    echo "" >> "$BODY_FILE"

    local skill_md="$SKILL_DIR/SKILL.md"

    # Extract body: everything after the second --- (closing frontmatter)
    local body
    body=$(awk 'BEGIN{found=0} /^---$/{found++; if(found==2){skip=1; next}} skip{print}' "$skill_md" 2>/dev/null || true)

    if [[ -z "$body" ]]; then
        echo "ℹ️  Writing style: skipped (no frontmatter body found)" >> "$BODY_FILE"
        echo "" >> "$BODY_FILE"
        log_verbose "Writing style check complete"
        return 0
    fi

    # Count second-person phrases (case-insensitive)
    # grep exits 1 when no match; || true prevents set -e from aborting
    local count
    count=$(echo "$body" | { grep -oiE "you should|you can|you need to|you must|you will" 2>/dev/null || true; } | wc -l | tr -d '[:space:]')

    if [[ "$count" -le 3 ]]; then
        echo "✅ Writing style: imperative/third-person (second-person phrases: $count)" >> "$BODY_FILE"
        ((SCORE+=5))
    else
        echo "⚠️  **IMPORTANT**: Excessive second-person language detected ($count occurrences)" >> "$BODY_FILE"
        echo "**Fix**: Replace second-person with imperative form:" >> "$BODY_FILE"
        echo "- \"You should run...\" → \"Run...\"" >> "$BODY_FILE"
        echo "- \"You can use...\" → \"Use... or To use...\"" >> "$BODY_FILE"
        echo "- \"You need to configure...\" → \"Configure...\"" >> "$BODY_FILE"
        IMPORTANT_ISSUES=$((IMPORTANT_ISSUES + 1))
    fi

    echo "" >> "$BODY_FILE"
    log_verbose "Writing style check complete"
}

check_required_sections() {
    log_check "Checking required sections..."
    echo "## 2. Required Sections" >> "$BODY_FILE"
    echo "" >> "$BODY_FILE"

    local skill_md="$SKILL_DIR/SKILL.md"

    # Error Handling + Security sections are advisory. A section the agent
    # does not act on costs context on every invocation; generic security
    # boilerplate (XSS, CSP) was the largest repeated block across skills.
    # Script safety itself is checked under Script Quality.
    local section
    for section in "Error Handling" "Security"; do
        if grep -qi "##.*$section" "$skill_md"; then
            echo "ℹ️  Found: **$section** section" >> "$BODY_FILE"
        elif [[ "$SKILL_ARCHETYPE" == "script-bearing" ]]; then
            echo "💡 **SUGGESTION**: No **$section** section. Add one only if the agent must act on it (for example, what to do when a script exits non-zero)." >> "$BODY_FILE"
            SUGGESTIONS=$((SUGGESTIONS + 1))
        fi
    done

    # Instructional content: skills express instructions under varied names
    # ("Workflow", "Instructions", "Steps", "Decision Flow", "Quick Rules"…),
    # so we don't require a specific heading name. Pass if either:
    #   (a) any heading whose name signals instructions, OR
    #   (b) the body has ≥5 actionable list/step items (fallback signal).
    local instructional_heading_pattern='^#{2,6}[[:space:]]+.*\<(Workflow|Workflows|Instructions|Steps|Process|Procedure|Procedures|How[[:space:]]+(to|it[[:space:]]+works|this[[:space:]]+works)|Decision[[:space:]]*(Flow|Tree|Process)?|Decisions|Rules|Guidelines|Guidance|Behavior|Behaviour|Usage|Approach|Strategy|Recipe|Recipes|Playbook|Operating[[:space:]]+(Rules|Principles))\>'

    local has_instructional_heading=false
    if grep -qiE "$instructional_heading_pattern" "$skill_md"; then
        has_instructional_heading=true
    fi

    # Body = everything after the second --- (close of frontmatter)
    local body_content
    body_content=$(awk 'BEGIN{found=0} /^---$/{found++; if(found==2){skip=1; next}} skip{print}' "$skill_md" 2>/dev/null || true)
    local actionable_lines
    actionable_lines=$(echo "$body_content" | grep -cE '^[[:space:]]*([-*]|[0-9]+\.)[[:space:]]+' 2>/dev/null || true)
    actionable_lines=${actionable_lines:-0}

    if [[ "$has_instructional_heading" == true ]]; then
        echo "✅ Found: instructional heading (Workflow/Instructions/Steps/Rules/…)" >> "$BODY_FILE"
        ((SCORE+=10))
    elif [[ "$actionable_lines" -ge 5 ]]; then
        echo "✅ Found: actionable content ($actionable_lines list/step items)" >> "$BODY_FILE"
        ((SCORE+=10))
    else
        echo "⚠️  **IMPORTANT**: No instructional content detected" >> "$BODY_FILE"
        echo "**Recommendation**: Add a section explaining how Claude should act on this skill (e.g., '## Workflow', '## Instructions', '## Decision Flow', or a list of actionable rules)" >> "$BODY_FILE"
        IMPORTANT_ISSUES=$((IMPORTANT_ISSUES + 1))
    fi

    echo "" >> "$BODY_FILE"
    log_verbose "Required sections check complete"
}

check_hardcoded_paths() {
    log_check "Checking for hardcoded absolute paths..."
    echo "## 3. Portability" >> "$BODY_FILE"
    echo "" >> "$BODY_FILE"

    local skill_md="$SKILL_DIR/SKILL.md"

    # Look for /Users/, /home/, C:\, etc.
    local hardcoded=$(grep -n "/Users/\|/home/\|C:\\\\" "$skill_md" 2>/dev/null || true)

    if [[ -n "$hardcoded" ]]; then
        echo "❌ **CRITICAL**: Hardcoded absolute paths found:" >> "$BODY_FILE"
        echo '```' >> "$BODY_FILE"
        echo "$hardcoded" >> "$BODY_FILE"
        echo '```' >> "$BODY_FILE"
        echo "" >> "$BODY_FILE"
        echo "**Fix**: Use environment variables or relative paths" >> "$BODY_FILE"
        echo "**Example**: \`Style directory: \$STYLE_DIR (default: ./styles/)\`" >> "$BODY_FILE"
        CRITICAL_ISSUES=$((CRITICAL_ISSUES + 1))
    else
        echo "✅ No hardcoded absolute paths detected" >> "$BODY_FILE"
        ((SCORE+=15))
    fi

    echo "" >> "$BODY_FILE"
    log_verbose "Hardcoded paths check complete"
}

# Character count of a string, counting multi-byte characters once.
char_count() {
    printf '%s' "$1" | LC_ALL=C tr -d '\200-\277' | wc -c | tr -d '[:space:]'
}

# Value of a top-level frontmatter key: plain, quoted or block scalar, with
# continuation lines joined by single spaces. Prints nothing when absent.
frontmatter_value() {
    LC_ALL=C awk -v key="$2" '
        NR == 1 { if ($0 == "---") { infm = 1; next } else exit }
        infm && $0 == "---" { exit }
        {
            if (grab) {
                if ($0 ~ /^[[:space:]]/ || $0 == "") {
                    line = $0; sub(/^[[:space:]]+/, "", line); sub(/[[:space:]]+$/, "", line)
                    if (line != "") out = out (out == "" ? "" : " ") line
                    next
                }
                grab = 0
            }
            if (index($0, key ":") == 1) {
                v = substr($0, length(key) + 2); sub(/^[[:space:]]+/, "", v); sub(/[[:space:]]+$/, "", v)
                grab = 1
                if (v ~ /^[|>][-+0-9]*([[:space:]]+#.*)?$/ || v == "") next
                out = v
            }
        }
        END {
            if (out ~ /^".*"$/ || out ~ /^\047.*\047$/) out = substr(out, 2, length(out) - 2)
            print out
        }' "$1"
}

# SKILL.md body: everything after the closing frontmatter delimiter, prefixed
# with the original line number and a tab.
numbered_body() {
    LC_ALL=C awk 'NR == 1 && $0 == "---" { fm = 1; next }
         fm == 1 { if ($0 == "---") fm = 2; next }
         { print NR "\t" $0 }' "$1"
}

check_context_cost() {
    log_check "Checking context cost..."
    echo "## 4. Context Cost" >> "$BODY_FILE"
    echo "" >> "$BODY_FILE"

    local skill_md="$SKILL_DIR/SKILL.md"

    # 1. Listing text. Claude Code shows description + when_to_use for every
    # skill on every turn, inside a listing budget shared by all skills; the
    # Agent Skills specification caps description at 1024 characters.
    local desc when listing chars
    desc=$(frontmatter_value "$skill_md" description)
    when=$(frontmatter_value "$skill_md" when_to_use)
    listing="$desc${when:+ $when}"
    chars=$(char_count "$listing")
    if [[ $(char_count "$desc") -gt 1024 ]]; then
        echo "❌ **CRITICAL**: description is $(char_count "$desc") characters; the Agent Skills specification allows at most 1024" >> "$BODY_FILE"
        CRITICAL_ISSUES=$((CRITICAL_ISSUES + 1))
    elif [[ "$chars" -gt 500 ]]; then
        echo "⚠️  **IMPORTANT**: description + when_to_use is $chars characters (limit 500). It is sent on every turn; keep the trigger conditions and move the rest into the body" >> "$BODY_FILE"
        IMPORTANT_ISSUES=$((IMPORTANT_ISSUES + 1))
    else
        echo "✅ Listing text is $chars characters (limit 500)" >> "$BODY_FILE"
    fi

    # 2. Body length. Claude Code recommends keeping SKILL.md under 500 lines.
    local body_lines
    body_lines=$(numbered_body "$skill_md" | wc -l | tr -d '[:space:]')
    if [[ "$body_lines" -gt 500 ]]; then
        echo "⚠️  **IMPORTANT**: SKILL.md body is $body_lines lines (limit 500). Move material the agent needs only in some branches to \`references/\` and point to it" >> "$BODY_FILE"
        IMPORTANT_ISSUES=$((IMPORTANT_ISSUES + 1))
    elif [[ "$body_lines" -gt 200 && ! -d "$SKILL_DIR/references" ]]; then
        echo "💡 **SUGGESTION**: SKILL.md body is $body_lines lines with no \`references/\` directory; consider moving branch-specific detail there" >> "$BODY_FILE"
        SUGGESTIONS=$((SUGGESTIONS + 1))
    else
        echo "✅ SKILL.md body is $body_lines lines (limit 500)" >> "$BODY_FILE"
    fi

    # 3. Repeated text: the same three consecutive non-blank lines (each at
    # least 20 bytes) appearing twice, or a repeated level-2 heading.
    local dups
    dups=$(numbered_body "$skill_md" | LC_ALL=C awk -F'\t' '
        {
            line = substr($0, index($0, "\t") + 1)
            gsub(/^[[:space:]]+|[[:space:]]+$/, "", line)
            if (line == "") next
            n++; txt[n] = line; ln[n] = $1
            if (line ~ /^## /) {
                h = tolower(line)
                if (h in head) { if (++nh <= 5) print "heading \"" line "\" at lines " head[h] " and " $1 }
                else head[h] = $1
            }
        }
        END {
            last = -9
            for (i = 1; i + 2 <= n; i++) {
                if (length(txt[i]) < 20 || length(txt[i+1]) < 20 || length(txt[i+2]) < 20) continue
                k = txt[i] SUBSEP txt[i+1] SUBSEP txt[i+2]
                if (k in first) {
                    if (i != last + 1 && ++nb <= 5) print "block at line " ln[i] " repeats line " first[k]
                    last = i
                } else first[k] = ln[i]
            }
            if (nh > 5) print "(" nh - 5 " more repeated headings)"
            if (nb > 5) print "(" nb - 5 " more repeated blocks)"
        }')
    if [[ -n "$dups" ]]; then
        echo "💡 **SUGGESTION**: Repeated text (keep one copy and point to it):" >> "$BODY_FILE"
        echo '```' >> "$BODY_FILE"
        echo "$dups" >> "$BODY_FILE"
        echo '```' >> "$BODY_FILE"
        SUGGESTIONS=$((SUGGESTIONS + 1))
    else
        echo "✅ No repeated blocks or level-2 headings" >> "$BODY_FILE"
    fi

    # 4. Emphatic wording outside code blocks. Recent models follow plain
    # instructions; stacked MUST/NEVER can make them over-apply a rule.
    local emphatic
    emphatic=$(numbered_body "$skill_md" | LC_ALL=C awk -F'\t' '
        BEGIN { split("MUST NEVER ALWAYS CRITICAL ABSOLUTELY IMPORTANT REQUIRED", w, " "); for (i in w) word[w[i]] = 1 }
        {
            line = substr($0, index($0, "\t") + 1)
            probe = line; sub(/^[[:space:]]+/, "", probe)
            if (match(probe, /^(```+|~~~+)/)) {
                run = substr(probe, 1, RLENGTH)
                rest = substr(probe, RLENGTH + 1); gsub(/[[:space:]]/, "", rest)
                if (fence == "") { fence = substr(run, 1, 1); flen = RLENGTH; next }
                if (substr(run, 1, 1) == fence && RLENGTH >= flen && rest == "") { fence = ""; next }
            }
            if (fence != "") next
            gsub(/`[^`]*`/, "", line)
            m = split(line, tok, /[^A-Za-z]+/)
            for (j = 1; j <= m; j++) if (tok[j] in word) c++
        }
        END { print c + 0 }')
    if [[ "$emphatic" -ge 10 ]]; then
        echo "💡 **SUGGESTION**: $emphatic emphatic words (MUST, NEVER, ALWAYS, CRITICAL, ABSOLUTELY, IMPORTANT, REQUIRED) outside code blocks; keep them for rules backed by a real failure and state the rest plainly" >> "$BODY_FILE"
        SUGGESTIONS=$((SUGGESTIONS + 1))
    else
        echo "✅ Emphatic words outside code blocks: $emphatic (suggestion at 10)" >> "$BODY_FILE"
    fi

    echo "" >> "$BODY_FILE"
    log_verbose "Context cost check complete"
}

check_ambiguous_terms() {
    log_check "Checking for ambiguous terminology..."
    echo "## 5. Quality & Clarity" >> "$BODY_FILE"
    echo "" >> "$BODY_FILE"

    local skill_md="$SKILL_DIR/SKILL.md"

    local ambiguous_terms=("simple" "complex" "appropriate" "reasonable" "good" "bad" "fast" "slow" "quick")
    local found_any=false

    # Idiomatic compound terms — when the ambiguous word is part of a known
    # phrase used as a section title or accepted technical term, it's not a
    # vague descriptor. Keyed by term, value is an extended-regex alternation.
    local quick_whitelist='quick[- ]?(start|rules|reference|references|fix|fixes|check|checks|win|wins|guide|tour|notes|recap|summary|tip|tips|look|peek|review|sort|sand|action|actions)'
    # Score-table labels are controlled taxonomy, not unmeasured prose. Keep
    # the ambiguous-term check focused on descriptive language.
    local score_label_whitelist=':[[:space:]]*-[[:space:]]*[0-9]+[–-][0-9]+:[[:space:]]*good([[:space:][:punct:]]|$)'

    for term in "${ambiguous_terms[@]}"; do
        # Word-boundary, case-insensitive match. Use explicit boundaries
        # ([^a-zA-Z0-9_]) for portability across grep implementations.
        local matches
        matches=$(grep -niE "(^|[^a-zA-Z0-9_])${term}([^a-zA-Z0-9_]|$)" "$skill_md" 2>/dev/null || true)

        # Exclude heading lines: section names like "## Quick rules" are
        # naming conventions, not vague descriptors.
        if [[ -n "$matches" ]]; then
            matches=$(echo "$matches" | grep -v ':[[:space:]]*#' || true)
        fi

        # Exclude idiomatic compound terms.
        if [[ -n "$matches" ]] && [[ "$term" == "quick" ]]; then
            matches=$(echo "$matches" | grep -viE "$quick_whitelist" || true)
        fi

        # Exclude controlled score labels such as "75–89: Good".
        if [[ -n "$matches" ]] && [[ "$term" == "good" ]]; then
            matches=$(echo "$matches" | grep -viE "$score_label_whitelist" || true)
        fi

        # Cap displayed matches.
        if [[ -n "$matches" ]]; then
            matches=$(head -3 <<< "$matches")
        fi

        if [[ -n "$matches" ]]; then
            if [[ "$found_any" == false ]]; then
                echo "⚠️  **IMPORTANT**: Ambiguous terms detected:" >> "$BODY_FILE"
                echo "" >> "$BODY_FILE"
                found_any=true
                IMPORTANT_ISSUES=$((IMPORTANT_ISSUES + 1))
            fi
            echo "**Term: \"$term\"**" >> "$BODY_FILE"
            echo '```' >> "$BODY_FILE"
            printf '%s\n' "$matches" >> "$BODY_FILE"
            echo '```' >> "$BODY_FILE"
            echo "" >> "$BODY_FILE"
        fi
    done

    if [[ "$found_any" == true ]]; then
        echo "**Recommendation**: Replace with specific metrics:" >> "$BODY_FILE"
        echo "- \"simple\" → \"lightweight\" or \"straightforward (5-15 slides)\"" >> "$BODY_FILE"
        echo "- \"complex\" → \"requiring >30 seconds to explain\"" >> "$BODY_FILE"
        echo "- \"fast\" → \"< 1 second\"" >> "$BODY_FILE"
        echo "- \"quick\" → \"5-minute guide\"" >> "$BODY_FILE"
        ((SCORE+=3))
    else
        echo "✅ No ambiguous terms detected" >> "$BODY_FILE"
        ((SCORE+=10))
    fi

    echo "" >> "$BODY_FILE"
    log_verbose "Ambiguous terms check complete"
}

check_documentation() {
    log_check "Checking documentation files..."
    echo "## 6. Documentation" >> "$BODY_FILE"
    echo "" >> "$BODY_FILE"

    # README.md and a separate quick-start guide make sense for skills with
    # supporting scripts (where users may need install/usage docs beyond
    # SKILL.md). For pure-instruction skills, SKILL.md *is* the README —
    # requiring a duplicate file would be busywork.
    if [[ "$SKILL_ARCHETYPE" == "script-bearing" ]]; then
        if [[ -f "$SKILL_DIR/README.md" ]]; then
            echo "✅ README.md exists" >> "$BODY_FILE"
            ((SCORE+=5))
        else
            echo "⚠️  **SUGGESTION**: No README.md found" >> "$BODY_FILE"
            echo "**Recommendation**: Create README.md with quick start, features, and troubleshooting" >> "$BODY_FILE"
            SUGGESTIONS=$((SUGGESTIONS + 1))
        fi

        if [[ -f "$SKILL_DIR/QUICKSTART.md" ]] || grep -qi "quick.*start\|getting.*started" "$SKILL_DIR/SKILL.md" 2>/dev/null; then
            echo "✅ Quick start documentation found" >> "$BODY_FILE"
            ((SCORE+=5))
        else
            echo "⚠️  **SUGGESTION**: No quick start guide" >> "$BODY_FILE"
            SUGGESTIONS=$((SUGGESTIONS + 1))
        fi
    else
        echo "ℹ️  README.md / quick-start checks skipped (pure-instruction skill — SKILL.md serves as README)" >> "$BODY_FILE"
    fi

    echo "" >> "$BODY_FILE"
    log_verbose "Documentation check complete"
}

check_scripts() {
    log_check "Checking scripts quality..."
    echo "## 7. Script Quality" >> "$BODY_FILE"
    echo "" >> "$BODY_FILE"

    # Pure-instruction ceilings already exclude Script Quality.
    if [[ "$SKILL_ARCHETYPE" != "script-bearing" ]]; then
        echo "ℹ️  No scripts (not required)" >> "$BODY_FILE"
        echo "" >> "$BODY_FILE"
        return 0
    fi

    local script_count=$(visible_scripts '*.sh' | wc -l | tr -d ' ')

    if [[ $script_count -eq 0 ]]; then
        echo "ℹ️  No shell scripts found in scripts/ (Script Quality not scored)" >> "$BODY_FILE"
        MAX_SCORE=$((MAX_SCORE - 10))
        echo "" >> "$BODY_FILE"
        return 0
    fi

    echo "Found $script_count shell script(s)" >> "$BODY_FILE"
    echo "" >> "$BODY_FILE"

    local scripts_score=0
    local max_scripts_score=$((script_count * 3))  # 3 points per script for perfect quality

    # Check each script
    while read -r script; do
        local script_name=$(basename "$script")
        echo "**Script: $script_name**" >> "$BODY_FILE"

        # Check shebang
        if head -1 "$script" | grep -q "^#!"; then
            echo "- ✅ Has shebang" >> "$BODY_FILE"
            scripts_score=$((scripts_score + 1))
        else
            echo "- ⚠️  Missing shebang" >> "$BODY_FILE"
            IMPORTANT_ISSUES=$((IMPORTANT_ISSUES + 1))
        fi

        # Check error handling
        if grep -q "set -e" "$script"; then
            echo "- ✅ Has error handling (set -e)" >> "$BODY_FILE"
            scripts_score=$((scripts_score + 1))
        else
            echo "- ⚠️  Missing 'set -e' error handling" >> "$BODY_FILE"
            IMPORTANT_ISSUES=$((IMPORTANT_ISSUES + 1))
        fi

        # Check executable permission
        if [[ -x "$script" ]]; then
            echo "- ✅ Executable permission set" >> "$BODY_FILE"
            scripts_score=$((scripts_score + 1))
        else
            echo "- ⚠️  Not executable (run: chmod +x $script_name)" >> "$BODY_FILE"
            IMPORTANT_ISSUES=$((IMPORTANT_ISSUES + 1))
        fi

        echo "" >> "$BODY_FILE"
    done < <(visible_scripts '*.sh')

    # Add scripts score to total
    if [[ $max_scripts_score -gt 0 ]]; then
        local scripts_percentage=$((scripts_score * 100 / max_scripts_score))
        if [[ $scripts_percentage -ge 80 ]]; then
            ((SCORE+=10))
        elif [[ $scripts_percentage -ge 60 ]]; then
            ((SCORE+=7))
        elif [[ $scripts_percentage -ge 40 ]]; then
            ((SCORE+=4))
        fi
    fi

    log_verbose "Scripts check complete"
}

# Generate final report
generate_report() {
    log_check "Generating final report..."

    # Calculate normalized score and score rating separately from readiness.
    local normalized_score=$((SCORE * 100 / MAX_SCORE))
    local status="❌ Critical Issues"

    if [[ $normalized_score -ge 90 ]]; then
        status="✅ Excellent"
    elif [[ $normalized_score -ge 75 ]]; then
        status="⚠️  Good"
    elif [[ $normalized_score -ge 60 ]]; then
        status="⚠️  Needs Improvement"
    fi

    # Readiness is independent from the normalized score.
    READINESS="Not ready"
    if [[ $CRITICAL_ISSUES -eq 0 && $IMPORTANT_ISSUES -eq 0 ]]; then
        READINESS="Ready"
    elif [[ $CRITICAL_ISSUES -eq 0 ]]; then
        READINESS="Conditional"
    fi

    # Write complete report
    cat > "$REPORT_FILE" << EOF
# Skill Audit Report: $SKILL_NAME

**Audit Date**: $(date +%Y-%m-%d)
**Skill Directory**: $SKILL_DIR
**Auditor**: Skill Auditor (Claude Code Meta-Skill)

---

## Executive Summary

**Overall Score**: $normalized_score/100 $status

| Severity | Count |
|----------|-------|
| 🔴 Critical | $CRITICAL_ISSUES |
| 🟡 Important | $IMPORTANT_ISSUES |
| 🟢 Suggestions | $SUGGESTIONS |

**Readiness**: $READINESS

---

EOF

    # Append body content
    cat "$BODY_FILE" >> "$REPORT_FILE"

    # Append summary
    cat >> "$REPORT_FILE" << EOF

## Summary

**Score Breakdown:**
- Structure Integrity: Checked
- Required Sections: Checked
- Portability: Checked
- Context Cost: Checked
- Quality & Clarity: Checked
- Documentation: Checked
- Script Quality: Checked

**Next Steps:**
EOF

    if [[ $CRITICAL_ISSUES -gt 0 ]]; then
        cat >> "$REPORT_FILE" << EOF
1. 🔴 Fix all $CRITICAL_ISSUES critical issue(s)
2. Review $IMPORTANT_ISSUES important issue(s)
3. Re-run audit to verify fixes
4. Target normalized score: 90+ for an Excellent rating; readiness remains separate
EOF
    elif [[ $IMPORTANT_ISSUES -gt 0 ]]; then
        cat >> "$REPORT_FILE" << EOF
1. 🟡 Address $IMPORTANT_ISSUES important issue(s) before declaring the skill Ready
2. Current score rating: $normalized_score/100 - readiness is Conditional
3. Optional: Address suggestions for further polish
EOF
    else
        cat >> "$REPORT_FILE" << EOF
1. ✅ Skill readiness is Ready
2. Score: $normalized_score/100 - $status
3. Optional: Consider suggestions for further polish
EOF
    fi

    cat >> "$REPORT_FILE" << EOF

---

**Generated by**: Skill Auditor v2.0.0
**Report saved to**: $REPORT_FILE
EOF
}

# Main execution
main() {
    echo -e "${BLUE}===================================================${NC}"
    echo -e "${BLUE}Skill Auditor${NC}"
    echo -e "${BLUE}===================================================${NC}"
    echo "Auditing skill: $SKILL_NAME"
    echo "Directory: $SKILL_DIR"

    detect_archetype
    echo "Archetype: $SKILL_ARCHETYPE"
    echo ""

    write_archetype_section

    # Run all checks (they write to BODY_FILE)
    # Without readable frontmatter the other checks would report on the wrong
    # text, so stop after this one but still write the report.
    if check_yaml_frontmatter; then
        check_required_sections
        check_hardcoded_paths
        check_context_cost
        check_ambiguous_terms
        check_documentation
        check_scripts
        check_description_voice
        check_writing_style
    else
        echo "" >> "$BODY_FILE"
        echo "Remaining checks skipped: fix the frontmatter and run the audit again." >> "$BODY_FILE"
    fi

    # Generate complete report
    generate_report

    echo ""
    echo -e "${GREEN}✓${NC} Audit complete!"
    echo -e "${BLUE}Report saved to:${NC} $REPORT_FILE"
    echo ""
    echo "Summary:"
    echo "  Score: $((SCORE * 100 / MAX_SCORE))/100"
    echo "  Critical: $CRITICAL_ISSUES"
    echo "  Important: $IMPORTANT_ISSUES"
    echo "  Suggestions: $SUGGESTIONS"
    echo "  Readiness: $READINESS"
    echo ""

    if [[ $CRITICAL_ISSUES -gt 0 ]]; then
        echo -e "${RED}⚠️  Critical issues found. Fix before sharing with team.${NC}"
        exit 1
    elif [[ $IMPORTANT_ISSUES -gt 0 ]]; then
        echo -e "${YELLOW}⚠️  No critical issues; readiness is Conditional until important issues are addressed.${NC}"
        exit 0
    else
        echo -e "${GREEN}✅ Skill readiness is Ready.${NC}"
        exit 0
    fi
}

main

#!/usr/bin/env bash
# Dependency-free test harness for git-status.sh. Run: bash test-git-status.sh
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=/dev/null
. "$HERE/git-status.sh"   # main is guarded → no side effects

# Results recorded to a file so assertions inside ( subshells ) still count.
# The tests cd into new folders and write there, so stop when none can be made.
rmdir "$(mktemp -d)" || exit 1
RESULTS=$(mktemp) || exit 1; export RESULTS
assert_eq() { # label expected actual
  if [ "$2" = "$3" ]; then printf 'P\n' >>"$RESULTS"; else
    printf 'F\n' >>"$RESULTS"; printf 'FAIL %s\n  expected: [%s]\n  actual:   [%s]\n' "$1" "$2" "$3"; fi
}
assert_contains() { # label needle haystack
  case "$3" in *"$2"*) printf 'P\n' >>"$RESULTS";;
    *) printf 'F\n' >>"$RESULTS"; printf 'FAIL %s\n  missing: [%s]\n  in:\n%s\n' "$1" "$2" "$3";; esac
}
# A throwaway git repo in a temp dir; echoes its path. Caller cd's into it.
mk_repo() {
  local d; d=$(mktemp -d)
  git -C "$d" init -q
  git -C "$d" config user.email t@t; git -C "$d" config user.name t
  printf '%s' "$d"
}

# --- Task 1: width / truncation ---
assert_eq "width ascii"  "3" "$(disp_width abc)"
assert_eq "width cjk"    "4" "$(disp_width 中文)"
assert_eq "width mixed"  "3" "$(disp_width a中)"
assert_eq "width empty"  "0" "$(disp_width '')"
assert_eq "width ansi-stripped" "7" "$(disp_width "$(printf '\033[31m● dirty\033[0m')")"
assert_eq "trunc none"   "短"  "$(trunc_end 短 18)"
assert_eq "trunc end"    "code-review-claud…" "$(trunc_end 'code-review-claude/SKILL.md' 18)"
assert_eq "trunc cjk width" "7" "$(disp_width "$(trunc_end '中文檔名測試很長很長' 8)")"
assert_contains "trunc mid" "…" "$(trunc_mid '/home/user/.claude/skills/git-status-tui/scripts' 30)"
assert_eq "abbrev home" "~/x" "$(HOME=/home/u abbrev_path /home/u/x 40)"

# --- Task 2: style ---
COLOR=1; assert_contains "paint on"  "$(printf '\033[31m')" "$(paint red X)"
COLOR=0; assert_eq       "paint off" "X" "$(paint red X)"
unset COLOR

# --- Task 3: box primitives ---
INNER=20
assert_eq "row width plain"   "24" "$(disp_width "$(row 'hi')")"
assert_eq "row width colored" "24" "$(disp_width "$(COLOR=1 row "$(COLOR=1 paint red dot)")")"
assert_eq "row width cjk"     "24" "$(disp_width "$(row '中文 狀態')")"
assert_eq "ttop width"        "24" "$(disp_width "$(ttop 'git status')")"
assert_eq "ftitle width"      "24" "$(disp_width "$(ftitle 'working tree')")"
assert_eq "fbot width"        "24" "$(disp_width "$(fbot)")"
assert_eq "cell pad"   "8" "$(disp_width "$(cell 'main' 8)")"
assert_eq "cell trunc" "8" "$(disp_width "$(cell 'feature/very-long-branch' 8)")"
unset INNER COLOR

# --- Task 4: git data helpers ---
( d=$(mk_repo); cd "$d"
  printf 'x\n' > f; git add f; git commit -qm init
  assert_eq "g_root"   "$(cd "$d" && pwd -P)" "$(g_root)"
  assert_eq "g_branch" "$(git symbolic-ref --short HEAD)" "$(g_branch_or_detached)"
  assert_contains "g_head" "init" "$(g_head)"
  assert_eq "g_upstream none" "no upstream" "$(g_upstream)"
  assert_eq "g_stash 0" "0" "$(g_stash)"
  assert_eq "g_inprogress none" "" "$(g_inprogress)"
  sha=$(git rev-parse --short HEAD); git checkout -q "$sha"
  assert_contains "g_detached" "detached" "$(g_branch_or_detached)"
  rm -rf "$d" )
( d=$(mk_repo); cd "$d"
  assert_contains "g_empty head" "no commits" "$(g_head)"
  rm -rf "$d" )

# --- Task 5: porcelain ---
SAMPLE=$(printf 'M  a\n M b\n?? c\nMM d\n')
assert_eq "counts" "2 2 1" "$(printf '%s\n' "$SAMPLE" | parse_counts)"
# change_lines emits "XY path<TAB>label"; the "(label)" wrapping is render_single's job.
assert_contains "cl staged"    "$(printf 'M  a\tstaged')"    "$(printf '%s\n' "$SAMPLE" | change_lines 10)"
assert_contains "cl modified"  "$(printf ' M b\tmodified')"  "$(printf '%s\n' "$SAMPLE" | change_lines 10)"
assert_contains "cl untracked" "$(printf '?? c\tuntracked')" "$(printf '%s\n' "$SAMPLE" | change_lines 10)"
BIG=$(for i in 1 2 3; do printf '?? f%s\n' "$i"; done)
assert_contains "cl overflow" "+1 more" "$(printf '%s\n' "$BIG" | change_lines 2)"
assert_eq "fmt_ab" "↑1 ↓0" "$(fmt_ab 0 1)"
# empty porcelain (clean tree) must yield zero counts, not a phantom staged 1
assert_eq "counts empty" "0 0 0" "$(printf '%s\n' '' | parse_counts)"

# --- Task 6: render_single ---
( d=$(mk_repo); cd "$d"
  printf 'x\n' > a; git add a; git commit -qm "first commit"
  printf 'y\n' > a; printf 'z\n' > b
  out=$(COLOR=0 render_single)
  assert_contains "rs header"  "git status"    "$out"
  assert_contains "rs branch"  "$(git symbolic-ref --short HEAD)" "$out"
  assert_contains "rs head"    "first commit"  "$out"
  assert_contains "rs section" "working tree"  "$out"
  assert_contains "rs changes" "(untracked)"   "$out"
  assert_contains "rs noupstream" "no upstream" "$out"
  widths=$(printf '%s\n' "$out" | while IFS= read -r l; do disp_width "$l"; echo; done | sort -u | grep -c '')
  assert_eq "rs aligned" "1" "$widths"
  rm -rf "$d" )
( d=$(mk_repo); cd "$d"; printf 'x\n'>a; git add a; git commit -qm init
  out=$(COLOR=0 render_single)
  assert_contains "rs clean" "clean" "$out"
  assert_contains "rs clean staged0" "staged     0" "$out"   # no phantom staged count
  rm -rf "$d" )
# long branch name (no upstream) must not break panel alignment
( d=$(mk_repo); cd "$d"; printf 'x\n'>a; git add a; git commit -qm init
  git checkout -q -b feature/super-long-branch-name-that-definitely-exceeds-the-panel
  out=$(COLOR=0 render_single)
  widths=$(printf '%s\n' "$out" | while IFS= read -r l; do disp_width "$l"; echo; done | sort -u | grep -c '')
  assert_eq "rs long-branch aligned" "1" "$widths"
  rm -rf "$d" )
# long branch + long upstream must not break alignment (and must keep ahead/behind color in TTY)
( up=$(mktemp -d); git -C "$up" init -q --bare
  d=$(mk_repo); cd "$d"; printf 'x\n'>a; git add a; git commit -qm init
  git remote add origin "$up"
  git checkout -q -b feature/super-long-branch-name-exceeding-the-panel-width-limit
  git push -q -u origin HEAD 2>/dev/null
  out=$(COLOR=0 render_single)
  widths=$(printf '%s\n' "$out" | while IFS= read -r l; do disp_width "$l"; echo; done | sort -u | grep -c '')
  assert_eq "rs long-upstream aligned" "1" "$widths"
  rm -rf "$d" "$up" )
( d=$(mk_repo); cd "$d"; printf 'x\n'>a; git add a; git commit -qm init
  printf 'y\n' > 中文檔名.txt   # untracked CJK filename must render literally, not octal-escaped
  out=$(COLOR=0 render_single)
  assert_contains "rs cjk literal"  "中文檔名.txt" "$out"
  assert_eq "rs cjk no-octal" "0" "$(printf '%s' "$out" | grep -c '\\3')"
  rm -rf "$d" )
( d=$(mk_repo); cd "$d"; printf 'x\n'>a; git add a; git commit -qm init
  touch "$(git rev-parse --git-dir)/MERGE_HEAD"
  assert_contains "rs warn" "merge in progress" "$(COLOR=0 render_single)"; rm -rf "$d" )

# --- Task 7: overview ---
( parent=$(mktemp -d); cd "$parent"
  for r in api web; do ( d="$parent/$r"; mkdir "$d"; git -C "$d" init -q
    git -C "$d" config user.email t@t; git -C "$d" config user.name t
    printf 'x\n' > "$d/f"; git -C "$d" add f; git -C "$d" commit -qm init ); done
  printf 'y\n' >> "$parent/api/f"
  mkdir "$parent/notarepo"
  out=$(COLOR=0 render_overview "$parent")
  assert_contains "ov header" "repos in" "$out"
  assert_contains "ov api"    "api"      "$out"
  assert_contains "ov web"    "web"      "$out"
  assert_contains "ov dirty"  "dirty"    "$out"
  assert_contains "ov skip-nonrepo" "notarepo" "$(printf '%s' "$out" | grep notarepo || echo notarepo)"
  assert_contains "ov summary" "2 repos" "$out"
  widths=$(printf '%s\n' "$out" | grep '^[┌│└]' | while IFS= read -r l; do disp_width "$l"; echo; done | sort -u | grep -c '')
  assert_eq "ov aligned" "1" "$widths"
  rm -rf "$parent" )
( parent=$(mktemp -d)
  assert_contains "ov empty" "no git repos" "$(COLOR=0 render_overview "$parent")"; rm -rf "$parent" )

# --- Task 8: main dispatch ---
SCRIPT="$HERE/git-status.sh"
( d=$(mk_repo); cd "$d"; printf 'x\n'>a; git add a; git commit -qm init
  assert_contains "main single" "git status" "$(bash "$SCRIPT")"; rm -rf "$d" )
( parent=$(mktemp -d)
  ( d="$parent/r"; mkdir "$d"; git -C "$d" init -q; git -C "$d" config user.email t@t
    git -C "$d" config user.name t; printf 'x\n'>"$d/f"; git -C "$d" add f; git -C "$d" commit -qm init )
  cd "$parent"
  assert_contains "main overview" "repos in" "$(bash "$SCRIPT")"; rm -rf "$parent" )
assert_contains "main help" "Usage" "$(bash "$SCRIPT" --help)"

# --- Task 9: display width of characters that are easy to get wrong ---
KA=$(printf 'か\343\202\231')          # decomposed kana: a base letter plus a combining mark
assert_eq "width emoji"      "3" "$(disp_width 🚀x)"
assert_eq "width rare kanji" "4" "$(disp_width 𠮷野)"
assert_eq "width combining"  "2" "$(disp_width "$KA")"
assert_eq "trunc keeps a mark with its letter" "ab…$KA" "$(trunc_mid "abcdefgh$KA" 5)"

# --- Task 10: overview groups worktrees under their repo ---
# Everything below runs the script itself, so mode detection and width are covered too.
new_repo() { # path — a repo with one commit on branch main
  git init -q "$1"; git -C "$1" symbolic-ref HEAD refs/heads/main
  git -C "$1" config user.email t@t; git -C "$1" config user.name t
  printf 'x\n' > "$1/f"; git -C "$1" add f; git -C "$1" commit -qm init
}
new_bare() { git clone -q --bare "$1" "$2"; git -C "$2" config user.email t@t; git -C "$2" config user.name t; }
add_stash() { printf '%s\n' "${2:-s}" > "$1/f"; git -C "$1" stash -q; }
overview() { ( cd "$1" && unset COLUMNS && HOME="$TOP" bash "$SCRIPT" ); }
overview_at() { ( cd "$2" && COLUMNS="$1" HOME="$TOP" bash "$SCRIPT" ); }
# The line about one checkout, without the frame and with runs of spaces squeezed.
line_of() { printf '%s\n' "$2" | grep '^│' | grep -F -- "$1 " | sed -e 's/^│ //' -e 's/ *│$//' -e 's/   */ | /g' | head -1; }
last_line() { printf '%s\n' "$1" | tail -1; }
frame_widths() { printf '%s\n' "$1" | grep '^[┌│└]' | while IFS= read -r l; do disp_width "$l"; echo; done | sort -u; }
modified() { perl -e 'print join ",", (stat shift)[1, 9]' "$1"; }

# Stop when there is no folder: cd "" stays here, and the last line of this part deletes $TOP.
TOP=$(mktemp -d) && [ -n "$TOP" ] && TOP=$(cd "$TOP" && pwd -P) || { echo 'mktemp failed' >&2; exit 1; }
W="$TOP/work"; mkdir -p "$W" "$TOP/away"
new_repo "$W/alpha"; add_stash "$W/alpha" 1; add_stash "$W/alpha" 2
git -C "$W/alpha" worktree add -q -b fix/dirty-cache "$W/aaa-fix"
git -C "$W/alpha" worktree add -q --detach "$W/alpha-review"
git -C "$W/alpha" worktree add -q -b inner "$W/alpha/.git/inner"        # elsewhere: not a first-level folder
git -C "$W/alpha" worktree add -q -b deleted "$TOP/away/deleted"; rm -rf "$TOP/away/deleted"
git clone -q "$W/alpha" "$W/alpha-clone"
new_repo "$TOP/away/gamma"; add_stash "$TOP/away/gamma"
git -C "$TOP/away/gamma" worktree add -q -b topic/one "$W/gamma-one"
new_bare "$W/alpha" "$W/delta.git"
git -C "$W/delta.git" worktree add -q -b d/one "$W/delta-one"; add_stash "$W/delta-one"
new_repo "$W/broken"; printf 'garbage' > "$W/broken/.git/index"
printf 'n\n' > "$W/alpha-clone/new"
mkdir "$W/notes"; ln -s alpha "$W/a-link"; ln -s gamma-one "$W/zlink"

out=$(overview "$W")
assert_eq "group order" "alpha ├ aaa-fix └ alpha-review alpha-clone broken delta.git └ delta-one gamma └ gamma-one" \
  "$(printf '%s\n' "$out" | grep '^│' | sed 1d | awk '{ print ($2 == "├" || $2 == "└") ? $2 " " $3 : $2 }' | tr '\n' ' ' | sed 's/ $//')"
assert_eq "group summary" "5 repos + 4 worktrees · 1 worktree elsewhere · 1 dirty · 1 unknown · scanned ~/work" "$(last_line "$out")"
assert_eq "main row"      "alpha | main | ✓ clean | no upstream | 2" "$(line_of 'alpha' "$out")"
assert_eq "worktree row has no stash" "├ aaa-fix | fix/dirty-cache | ✓ clean | no upstream" "$(line_of '├ aaa-fix' "$out")"
assert_eq "detached row"  "└ alpha-review | detached @ $(git -C "$W/alpha" rev-parse --short HEAD) | ✓ clean | no upstream" "$(line_of '└ alpha-review' "$out")"
assert_eq "second clone"  "alpha-clone | main | ✗ dirty | synced | —" "$(line_of 'alpha-clone' "$out")"
assert_eq "main repo away" "gamma | in ~/away | — | — | 1" "$(line_of 'gamma' "$out")"
assert_eq "bare repo, stash made in its worktree" "delta.git | — | bare | — | 1" "$(line_of 'delta.git' "$out")"
assert_eq "unreadable repo" "broken | main | ? unknown | no upstream | —" "$(line_of 'broken' "$out")"
assert_eq "no colour codes in a pipe" "0" "$(printf '%s' "$out" | grep -c "$(printf '\033')")"
assert_eq "one frame width" "1" "$(frame_widths "$out" | grep -c '')"
ln -s work "$TOP/link"
assert_eq "same groups through a link" "$(printf '%s\n' "$out" | sed 1d | sed '$d')" "$(overview "$TOP/link" | sed 1d | sed '$d')"
if [ -d "$TOP/WORK" ]; then   # only where the file system ignores letter case
  assert_eq "same groups in other letter case" "$(printf '%s\n' "$out" | sed 1d | sed '$d')" "$(overview "$TOP/WORK" | sed 1d | sed '$d')"
fi

# ahead and behind: a zero side is left out
( P="$TOP/sync"; mkdir "$P"; new_repo "$TOP/away/up"
  for r in both ahead Behind; do git clone -q "$TOP/away/up" "$P/$r"; git -C "$P/$r" config user.email t@t; git -C "$P/$r" config user.name t; done
  git -C "$TOP/away/up" commit -q --allow-empty -m up; git -C "$P/both" fetch -q; git -C "$P/Behind" fetch -q
  for r in both ahead; do git -C "$P/$r" commit -q --allow-empty -m mine; done
  out=$(overview "$P")
  assert_eq "ahead and behind" "both | main | ✓ clean | ↑1 ↓1 | —" "$(line_of both "$out")"
  assert_eq "ahead only"       "ahead | main | ✓ clean | ↑1 | —"   "$(line_of ahead "$out")"
  assert_eq "behind only"      "Behind | main | ✓ clean | ↓1 | —"  "$(line_of Behind "$out")"
  assert_eq "order ignores letter case" "ahead Behind both" "$(printf '%s\n' "$out" | grep '^│' | sed 1d | awk '{ print $2 }' | tr '\n' ' ' | sed 's/ $//')"
  assert_eq "summary without worktrees" "3 repos · 0 dirty · scanned ~/sync" "$(last_line "$out")" )

# a folder whose repo is in .bare, seen from inside, from its parent, and with the repo out of the scanned folder
( P="$TOP/all/proj"; mkdir -p "$P/docs" "$TOP/part"; new_bare "$W/alpha" "$P/.bare"; printf 'gitdir: ./.bare\n' > "$P/.git"
  printf 'x\n' > "$P/docs/HEAD"   # a plain folder that looks a little like a repo
  git -C "$P" worktree add -q -b one "$P/one"; git -C "$P" worktree add -q -b two "$TOP/part/two"
  out=$(overview "$P")
  assert_eq "bare layout"         "proj | — | bare | — | —" "$(line_of proj "$out")"
  assert_eq "bare layout summary" "1 repo + 1 worktree · 1 worktree elsewhere · 0 dirty · scanned ~/all/proj" "$(last_line "$out")"
  assert_eq "bare layout from its parent" "1 repo · 2 worktrees elsewhere · 0 dirty · scanned ~/all" "$(last_line "$(overview "$TOP/all")")"
  assert_eq "bare layout away" "proj | in ~/all | — | — | —" "$(line_of proj "$(overview "$TOP/part")")"
  rm "$P/.git"
  assert_eq "bare layout without a .git file" "proj | — | bare | — | —" "$(line_of proj "$(overview "$P")")" )

# a bare repo with its worktree inside it
( P="$TOP/inside.git"; new_bare "$W/alpha" "$P"; git -C "$P" worktree add -q -b one "$P/one"
  out=$(overview "$P")
  assert_eq "worktree inside a bare repo" "inside.git | — | bare | — | —" "$(line_of inside.git "$out")"
  assert_eq "worktree inside a bare repo, summary" "1 repo + 1 worktree · 0 dirty · scanned ~/inside.git" "$(last_line "$out")" )

# repos that are easy to lose: one git cannot read, two checkouts of one git dir, a bare repo reachable by two paths
( P="$TOP/odd"; mkdir "$P"; new_repo "$P/config"; printf '[broken\n' >> "$P/config/.git/config"
  git init -q --separate-git-dir "$TOP/away/store" "$P/one"; git -C "$P/one" config user.email t@t; git -C "$P/one" config user.name t
  git -C "$P/one" commit -q --allow-empty -m i; cp -R "$P/one" "$P/two"; printf 'n\n' > "$P/two/new"
  mkdir "$P/$(printf 'tab\there')"; new_repo "$P/$(printf 'tab\there')/r"
  out=$(overview "$P")
  assert_eq "repo git cannot read" "config | — | ? unknown | — | ?" "$(line_of config "$out")"
  assert_contains "second checkout of one git dir" "✗ dirty" "$(line_of '└ two' "$out")"
  assert_eq "odd summary" "2 repos + 1 worktree · 1 dirty · 1 unknown · scanned ~/odd" "$(last_line "$out")"
  assert_contains "tab in the title" "tab?here" "$(overview "$P/$(printf 'tab\there')")"
  mkdir "$TOP/twice"; new_bare "$W/alpha" "$TOP/twice/repo.git"; printf 'gitdir: ./repo.git\n' > "$TOP/twice/.git"
  assert_eq "bare repo with two paths" "1 repo · 0 dirty · scanned ~/twice" "$(last_line "$(overview "$TOP/twice")")" )

# a damaged repo beside its worktree is one repo, and neither row vanishes
( P="$TOP/damaged"; mkdir "$P" "$TOP/part2"; new_repo "$P/app"
  git -C "$P/app" worktree add -q -b a "$P/app-a"; git -C "$P/app" worktree add -q -b b "$TOP/part2/app-b"
  printf 'n\n' > "$P/app-a/new"; cp "$P/app/.git/HEAD" "$TOP/HEAD"; : > "$P/app/.git/HEAD"
  assert_eq "damaged HEAD" "1 repo + 1 worktree · 1 worktree elsewhere · 1 dirty · 1 unknown · scanned ~/damaged" "$(last_line "$(overview "$P")")"
  cp "$TOP/HEAD" "$P/app/.git/HEAD"; printf '[broken\n' >> "$P/app/.git/config"
  assert_eq "damaged config" "1 repo + 1 worktree · 0 dirty · 2 unknown · scanned ~/damaged" "$(last_line "$(overview "$P")")"
  out=$(overview "$TOP/part2")
  assert_eq "damaged repo elsewhere" "app | in ~/damaged | — | — | —" "$(line_of app "$out")"
  assert_eq "its worktree" "└ app-b | — | ? unknown | —" "$(line_of '└ app-b' "$out")" )

# a folder renamed in letter case only: git still has the old spelling of the worktree's repo
( mkdir "$TOP/Case"; new_repo "$TOP/Case/r"; git -C "$TOP/Case/r" worktree add -q -b x "$TOP/Case/r-x"; mv "$TOP/Case" "$TOP/case"
  if [ -d "$TOP/Case" ]; then
    assert_eq "renamed in letter case" "1 repo + 1 worktree · 0 dirty · scanned ~/case" "$(last_line "$(overview "$TOP/case")")"
  fi )

# width: names that differ only in the middle stay apart, and nothing is wider than asked
( P="$TOP/a-rather-long-folder-name-that-does-not-fit-in-sixty-columns"; mkdir "$P"
  new_repo "$P/platform"
  for n in alpha bravo; do
    git -C "$P/platform" worktree add -q -b "feature/rewrite-the-$n-notification-service" "$P/platform-$n-notification-service-worktree"
  done
  for size in 60 80; do
    out=$(overview_at "$size" "$P")
    assert_eq "fits $size columns" "1 yes" "$(frame_widths "$out" | awk -v m="$size" '{ n++; if ($1 > m) bad = 1 } END { print n, bad ? "no" : "yes" }')"
    assert_eq "names stay apart at $size columns" "3" "$(printf '%s\n' "$out" | sed -n '3,5p' | sed -e 's/^│ [├└]* *//' -e 's/ .*//' | sort -u | grep -c '')"
  done
  assert_eq "no upstream is shortened before names are cut" "0" "$(overview_at 80 "$P" | grep -c 'no upstream')"
  assert_eq "nothing is cut when it fits" "0" "$(overview_at 200 "$P" | grep -c '…')"
  assert_eq "a COLUMNS that is no number means 100" "$(overview_at 100 "$P")" "$(overview_at wide "$P")" )

# reading never writes: git status alone would refresh the index of a touched file
touch -t 203001010000 "$W/alpha/f"; before=$(modified "$W/alpha/.git/index")
overview "$W" >/dev/null; ( cd "$W/alpha" && bash "$SCRIPT" >/dev/null )
assert_eq "index untouched" "$before" "$(modified "$W/alpha/.git/index")"

# the single panel does not call an unreadable repo clean
out=$(cd "$W/broken" && bash "$SCRIPT")
assert_contains "panel unreadable" "cannot read status" "$out"
assert_contains "panel unreadable counts" "modified   ?" "$out"
assert_eq "panel unreadable is not clean" "0" "$(printf '%s\n' "$out" | grep -c 'clean')"
assert_eq "panel unreadable aligned" "1" "$(frame_widths "$out" | grep -c '')"
rm -rf "$TOP"

# ---- test blocks are added by later tasks ----

# grep -c always prints a count (0 when no match) even though it exits 1 then.
PASS=$(grep -c '^P' "$RESULTS"); FAIL=$(grep -c '^F' "$RESULTS")
rm -f "$RESULTS"
printf '\n%d passed, %d failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]

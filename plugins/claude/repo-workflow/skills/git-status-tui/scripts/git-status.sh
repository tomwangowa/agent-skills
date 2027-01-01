#!/usr/bin/env bash
# git-status.sh — read-only git status dashboard (single repo) / overview (parent dir).
# Requires: git, perl. bash 3.2 compatible. Source-safe (main is guarded).
#
# NOTE: `set -e` is intentionally NOT used. Many steps rely on non-zero exits
# being normal (`grep -c` with no match, `[ -n "$x" ] && …`), and errexit at
# file scope would also abort when this file is sourced for testing. `set -u`
# is scoped inside main() only.

# Perl shared by _udisp and draw_overview. Marks are tested before wide characters because
# U+3099 is both. cut() works on whole clusters, so a mark never loses its letter.
_PERL_TEXT='
  sub width {
    my $n = 0;
    $n += /[\p{Mn}\p{Me}\p{Cf}\x{1160}-\x{11FF}]/ ? 0 : /[\p{Ea=W}\p{Ea=F}]/ ? 2 : 1 for split //, $_[0];
    return $n;
  }
  sub take {
    my ($room, @clusters) = @_;
    my @taken;
    for (@clusters) { last if ($room -= width($_)) < 0; push @taken, $_; }
    return @taken;
  }
  # cut <text> <max> <share of the room for the head>: share 1 cuts at the end.
  sub cut {
    my ($s, $max, $share) = @_;
    return $s if width($s) <= $max;
    my @c = $s =~ /\X/g;
    my $head = int(($max - 1) * $share);
    return join "", take($head, @c), "\x{2026}", reverse take($max - 1 - $head, reverse @c);
  }
'

# _udisp <mode> [max]  — reads string on STDIN. mode: width | trunc_end | trunc_mid.
# ANSI escapes are stripped before measuring so visible width is used.
_udisp() {
  perl -CSDA -e "$_PERL_TEXT"'
    my ($mode, $max) = @ARGV;
    my $s = do { local $/; <STDIN> };
    $s =~ s/\x1b\[[0-9;]*m//g;
    print $mode eq "width" ? width($s) : cut($s, $max, $mode eq "trunc_end" ? 1 : 0.5);
  ' "$1" "${2:-0}"
}

disp_width() { [ -z "${1:-}" ] && { printf '0'; return; }; printf '%s' "$1" | _udisp width; }
trunc_end()  { printf '%s' "$1" | _udisp trunc_end "$2"; }
trunc_mid()  { printf '%s' "$1" | _udisp trunc_mid "$2"; }

# abbrev_path <path> <maxwidth>  — replace $HOME with ~, middle-truncate if too wide.
abbrev_path() {
  local p="$1"
  case "$p" in
    "$HOME") p="~";;
    "$HOME"/*) p="~${p#"$HOME"}";;
  esac
  if [ "$(disp_width "$p")" -le "$2" ]; then printf '%s' "$p"; else trunc_mid "$p" "$2"; fi
}

main() {
  set -u
  case "${1:-}" in
    -h|--help)
      printf 'Usage: git-status.sh\n'
      printf '  Inside a git repo  → detailed single-repo status panel.\n'
      printf '  In a non-repo dir  → one-line overview of first-level git repos.\n'
      printf '  Read-only; never fetches. NO_COLOR honored; color off when not a TTY.\n'
      return 0;;
  esac
  : "${HOME:=/}"
  init_style
  init_width
  # Compare the answer: git also exits 0 when it prints "false" (bare repo, .bare layout).
  if [ "$(git rev-parse --is-inside-work-tree 2>/dev/null)" = true ]; then
    render_single
  else
    render_overview "$(pwd)"
  fi
}

# bar <n> — print n box-drawing horizontal chars.
# Print directly; do NOT accumulate the multibyte char into a quoted var
# (`s="$s─"`) — that trips a bash 3.2 set -u parser bug in subshells.
bar() { local n="$1" i=0; while [ "$i" -lt "$n" ]; do printf '─'; i=$((i+1)); done; }

# titled top corner: ┌─ title ───────┐
ttop() { local t="$1" w k; w=$(disp_width "$t"); k=$((INNER-1-w)); [ "$k" -lt 0 ] && k=0
  printf '┌─ %s ' "$t"; bar "$k"; printf '┐'; }

# titled separator: ├─ title ───────┤
ftitle() { local t="$1" w k; w=$(disp_width "$t"); k=$((INNER-1-w)); [ "$k" -lt 0 ] && k=0
  printf '├─ %s ' "$t"; bar "$k"; printf '┤'; }

# bottom corner
fbot() { printf '└'; bar $((INNER+2)); printf '┘'; }

# content row, padded to INNER (ANSI-aware). Caller must pre-fit content (no truncation here).
row() { local c="$1" w pad; w=$(disp_width "$c"); pad=$((INNER-w)); [ "$pad" -lt 0 ] && pad=0
  printf '│ %s%*s │' "$c" "$pad" ""; }

# cell <plain-text> <width> — truncate (plain) then left-pad to exact display width.
# The overview draws its own cells now; only the tests still call this.
cell() { local t w pad; t=$(trunc_end "$1" "$2"); w=$(disp_width "$t"); pad=$(($2-w)); [ "$pad" -lt 0 ] && pad=0
  printf '%s%*s' "$t" "$pad" ""; }

g_root() { git rev-parse --show-toplevel 2>/dev/null; }

g_branch_or_detached() {
  local b; b=$(git symbolic-ref --short -q HEAD 2>/dev/null)
  if [ -n "$b" ]; then printf '%s' "$b"
  else printf 'HEAD detached @ %s' "$(git rev-parse --short HEAD 2>/dev/null)"; fi
}

g_head() {
  local h; h=$(git log -1 --format='%h %s' 2>/dev/null)
  if [ -n "$h" ]; then printf '%s' "$h"; else printf 'no commits yet'; fi
}

g_upstream() { git rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null || printf 'no upstream'; }

# prints "<behind>\t<ahead>" or empty when no upstream
g_aheadbehind() { git rev-list --left-right --count '@{u}...HEAD' 2>/dev/null; }

g_stash() { git stash list 2>/dev/null | grep -c '' | tr -d ' '; }

# prints a marker name if a merge/rebase/cherry-pick/revert is in progress, else empty
g_inprogress() {
  local gd; gd=$(git rev-parse --git-dir 2>/dev/null) || return 0
  if   [ -d "$gd/rebase-merge" ] || [ -d "$gd/rebase-apply" ]; then printf 'rebase'
  elif [ -f "$gd/MERGE_HEAD" ];       then printf 'merge'
  elif [ -f "$gd/CHERRY_PICK_HEAD" ]; then printf 'cherry-pick'
  elif [ -f "$gd/REVERT_HEAD" ];      then printf 'revert'; fi
}

# prints "N M" = submodule count, dirty count (empty when none)
g_submodules() {
  local s; s=$(git submodule status 2>/dev/null)
  [ -z "$s" ] && return 0
  local n dirty
  n=$(printf '%s\n' "$s" | grep -c '')
  dirty=$(printf '%s\n' "$s" | grep -c '^+')
  printf '%s %s' "$n" "$dirty"
}

# parse_counts — reads `git status --porcelain=v1` on STDIN, prints "STAGED MODIFIED UNTRACKED".
parse_counts() {
  awk '
    /^$/ { next }
    /^\?\?/ { u++; next }
    { x = substr($0,1,1); y = substr($0,2,1) }
    (x != " " && x != "?") { s++ }
    (y == "M" || y == "D") { m++ }
    END { printf "%d %d %d", s+0, m+0, u+0 }
  '
}

# change_lines <limit> — reads porcelain on STDIN, prints up to <limit> formatted rows
# (plain text; caller wraps each in row()). Appends "… +N more" when truncated.
change_lines() {
  local limit="$1"
  awk -v lim="$limit" '
    /^$/ { next }
    { total++; lines[total] = $0 }
    END {
      shown = (total < lim) ? total : lim
      for (i = 1; i <= shown; i++) {
        xy = substr(lines[i],1,2); path = substr(lines[i],4)
        if (xy ~ /^\?\?/)                lbl = "untracked"
        else if (substr(xy,1,1) != " ")  lbl = "staged"
        else                             lbl = "modified"
        printf "%s %s\t%s\n", xy, path, lbl
      }
      if (total > shown) printf "… +%d more\n", total - shown
    }
  '
}

# fmt_ab <behind> <ahead> — "↑ahead ↓behind"
fmt_ab() { printf '↑%s ↓%s' "$2" "$1"; }

# count_dot <count> <colour when not 0> — "?" is a count that could not be read.
count_dot() { case "$1" in 0) paint green '●';; '?') paint yellow '●';; *) paint "$2" '●';; esac; }

# render_single — prints the single-repo panel for CWD's repo. Read-only.
render_single() {
  INNER=58
  local root name branch head up ab inprog porc counts s m u subs readable=1
  root=$(g_root); name=$(basename "$root")
  branch=$(g_branch_or_detached); head=$(g_head); up=$(g_upstream)
  inprog=$(g_inprogress)
  # -c core.quotePath=false so CJK/UTF-8 filenames show literally (not "\3xx" octal).
  # Without --no-optional-locks, git status rewrites .git/index.
  if porc=$(git --no-optional-locks -c core.quotePath=false status --porcelain=v1 2>/dev/null); then
    counts=$(printf '%s\n' "$porc" | parse_counts); set -- $counts; s=$1; m=$2; u=$3
  else
    readable=0; s='?'; m='?'; u='?'
  fi

  ttop 'git status'; printf '\n'

  if [ -n "$inprog" ]; then row "$(paint red "⚠ $inprog in progress")"; printf '\n'; fi

  row "$(trunc_end "repo    $name    $(abbrev_path "$root" 36)" "$INNER")"; printf '\n'

  # Pre-fit plain components to a budget, THEN paint, THEN row. Never wrap a
  # painted string in trunc_end — _udisp strips ANSI, which would drop color.
  case "$branch" in
    *detached*) row "$(trunc_end "branch  $branch" "$INNER")";;
    *)
      if [ "$up" = "no upstream" ]; then
        # "branch  " (8) + branch + "   " (3) + "no upstream" (11) = INNER
        row "branch  $(trunc_end "$branch" $((INNER-8-3-11)))   $(paint yellow 'no upstream')"
      else
        ab=$(g_aheadbehind); set -- $ab
        abp=$(fmt_ab "${1:-0}" "${2:-0}"); abw=$(disp_width "$abp")
        # fixed parts: "branch  "(8) + "   "(3) + ab + "  →  "(5) = 16 + abw
        avail=$((INNER-16-abw)); [ "$avail" -lt 10 ] && avail=10
        bb=$((avail/2)); ub=$((avail-bb))
        row "branch  $(trunc_end "$branch" "$bb")   $(paint yellow "$abp")  →  $(trunc_end "$up" "$ub")"
      fi;;
  esac
  printf '\n'

  row "$(trunc_end "head    $head" "$INNER")"; printf '\n'

  subs=$(g_submodules)
  [ -n "$subs" ] && { set -- $subs; row "submod  $1 ($2 dirty)"; printf '\n'; }

  ftitle 'working tree'; printf '\n'
  row "$(count_dot "$s" yellow) staged     $s"; printf '\n'
  row "$(count_dot "$m" red) modified   $m"; printf '\n'
  row "$(count_dot "$u" red) untracked  $u"; printf '\n'
  row "$(paint green '●') stash      $(g_stash)"; printf '\n'

  ftitle 'changes'; printf '\n'
  if [ "$readable" = 0 ]; then
    row "$(paint yellow '(cannot read status)')"; printf '\n'
  elif [ -n "$porc" ]; then
    printf '%s\n' "$porc" | change_lines 10 | while IFS=$'\t' read -r left label; do
      if [ -n "$label" ]; then
        suffix="  ($label)"
        body=$(trunc_end "$left" $((INNER - $(disp_width "$suffix"))))
        row "$body$suffix"
      else
        row "$left"
      fi
      printf '\n'
    done
  else
    row "$(paint green '(clean working tree)')"; printf '\n'
  fi

  fbot; printf '\n'
}

# phys_dir <dir> — its path without symlinks, so that paths from git and from the shell compare equal.
# Not the builtin pwd: on a file system that ignores letter case it keeps the case that was typed.
phys_dir() { ( cd "$1" 2>/dev/null && env pwd -P ); }

# emit_row <repo key> <main|linked> <name> <branch> <state> <sync> <stash>
# NUL-separated, because names may hold tabs or newlines and a field may be empty.
emit_row() { printf '%s\0' "$@"; }

# repo_name_path <path> <bare: 0|1> — the folder a repo is named after: proj for proj/.bare.
repo_name_path() {
  case "$2${1##*/}" in 1.*) printf '%s' "${1%/*}";; *) printf '%s' "$1";; esac
}

# Not `git stash list`: that refuses to run in a bare repo.
count_stash() { git -C "$1" rev-list --walk-reflogs --count refs/stash 2>/dev/null || printf '0'; }

# read_checkout <dir> — sets BRANCH, STATE and SYNC.
read_checkout() {
  local d="$1" out ahead behind
  if out=$(set -o pipefail
      git --no-optional-locks -C "$d" status --porcelain=v2 --branch 2>/dev/null | LC_ALL=C awk '
        /^# branch\.head / { head = $3 }
        /^# branch\.ab /   { ahead = substr($3, 2); behind = substr($4, 2) }
        !/^#/              { dirty = 1 }
        END { print (dirty ? "dirty" : "clean"), (ahead == "" ? "- -" : ahead " " behind), head }'); then
    set -- $out; STATE=$1; ahead=$2; behind=$3; BRANCH=${4:-}
  else
    STATE=unknown; BRANCH=''
    set -- $(git -C "$d" rev-list --left-right --count '@{u}...HEAD' 2>/dev/null)
    behind=${1:--}; ahead=${2:--}
  fi
  case "$BRANCH" in
    ''|'(detached)')
      BRANCH=$(git -C "$d" symbolic-ref --short -q HEAD 2>/dev/null) ||
        BRANCH="detached @ $(git -C "$d" rev-parse --short HEAD 2>/dev/null)";;
  esac
  case "$ahead $behind" in
    '- -') SYNC='no upstream';;
    '0 0') SYNC='synced';;
    *' 0') SYNC="↑$ahead";;
    '0 '*) SYNC="↓$behind";;
    *)     SYNC="↑$ahead ↓$behind";;
  esac
}

# scan_unreadable <dir> <physical dir> — a repo or worktree that git cannot read (a damaged config, for example)
# must not vanish: emits it as unknown, with the repo key read from the files git would use.
# A worktree whose repo is gone points to a git dir that does not exist, so it gets no row.
scan_unreadable() {
  local d="$1" phys="$2" nl=$'\n' gitdir='' common='' name kind=linked stash=''
  name=${d##*/}
  if [ -f "$d/.git" ]; then
    IFS= read -r gitdir < "$d/.git"; gitdir=${gitdir#gitdir: }
    case "$gitdir" in /*) ;; *) gitdir="$phys/$gitdir";; esac
  elif [ -d "$d/.git" ]; then
    gitdir="$phys/.git"
  elif [ -d "$d/objects" ] && [ -d "$d/refs" ]; then
    gitdir=$phys; name=$(repo_name_path "$d" 1); name=${name##*/}
  fi
  [ -f "$gitdir/HEAD" ] && gitdir=$(phys_dir "$gitdir") || return 0
  common=$gitdir
  if [ -f "$gitdir/commondir" ]; then
    IFS= read -r common < "$gitdir/commondir"
    case "$common" in /*) ;; *) common="$gitdir/$common";; esac
    common=$(phys_dir "$common") || return 0
  fi
  if [ "$gitdir" = "$common" ]; then
    case "$MAINS" in *"$nl$common$nl"*) ;; *) kind=main; stash='?'; MAINS="$MAINS$common$nl";; esac
  fi
  emit_row "$common" "$kind" "$name" '—' unknown '—' "$stash"
  SEEN="$SEEN$phys$nl"
  KEYS[${#KEYS[@]}]=$common; DIRS[${#DIRS[@]}]=$phys
}

# scan_dir <dir> — emits the row of the checkout or bare repo whose top is <dir>, unless it was emitted before.
# Reads and extends the lists of scan_repos: SEEN, MAINS, KEYS, DIRS.
scan_dir() {
  local d="$1" nl=$'\n' phys out bare gitdir common name kind=linked stash=''
  [ -e "$d/.git" ] || [ -f "$d/HEAD" ] || return 0
  phys=$(phys_dir "$d") || return 0
  case "$SEEN" in *"$nl$phys$nl"*) return 0;; esac
  out=$(git -C "$phys" rev-parse --is-bare-repository --is-inside-work-tree --git-dir --git-common-dir 2>/dev/null) || {
    scan_unreadable "$d" "$phys"
    return 0
  }
  case "$out" in
    "true$nl"*)            bare=1;;
    "false${nl}true$nl"*)  bare=0;;
    *)                     return 0;;
  esac
  out=${out#*"$nl"*"$nl"}; gitdir=${out%%"$nl"*}; common=${out#*"$nl"}
  case "$gitdir" in /*) ;; *) gitdir="$phys/$gitdir";; esac
  case "$common" in /*) ;; *) common="$phys/$common";; esac
  gitdir=$(phys_dir "$gitdir"); common=$(phys_dir "$common")
  # git also answers for a plain folder inside a repo; only the top of a checkout counts.
  [ -f "$d/.git" ] || [ "$gitdir" = "$phys" ] || [ "$gitdir" = "$(phys_dir "$d/.git")" ] || return 0

  name=$(repo_name_path "$d" "$bare"); name=${name##*/}
  if [ "$bare" = 1 ]; then BRANCH='—'; STATE=bare; SYNC='—'; else read_checkout "$phys"; fi
  if [ "$gitdir" = "$common" ]; then
    case "$MAINS" in
      *"$nl$common$nl"*)
        # A bare repo reached by its other path is listed already. A second checkout that uses the same
        # git dir is no second repo, but its state still counts.
        [ "$bare" = 0 ] || return 0;;
      *) kind=main; stash=$(count_stash "$phys"); MAINS="$MAINS$common$nl";;
    esac
  fi
  emit_row "$common" "$kind" "$name" "$BRANCH" "$STATE" "$SYNC" "$stash"
  SEEN="$SEEN$phys$nl"
  KEYS[${#KEYS[@]}]=$common; DIRS[${#DIRS[@]}]=$phys
}

# scan_worktrees <repo key> <dir> <base> — emits what the scan of the first level did not find: the main repo
# when it is not there, and the number of worktrees in other places.
scan_worktrees() {
  local key="$1" dir="$2" base="$3" nl=$'\n' line path main='' bare=0 away=0 home parent
  while IFS= read -r line; do
    case "$line" in
      'worktree '*)
        path=${line#worktree }
        if [ -z "$main" ]; then main=$path; continue; fi   # git lists the main repo first
        [ -e "$path/.git" ] || continue                    # deleted by hand, but still registered
        case "$SEEN" in *"$nl$(phys_dir "$path")$nl"*) ;; *) away=$((away+1));; esac;;
      bare) bare=1;;
    esac
  done < <(git -C "$dir" worktree list --porcelain 2>/dev/null)
  [ "$away" -eq 0 ] || emit_row "$key" elsewhere "$away" '' '' '' ''

  case "$MAINS" in *"$nl$key$nl"*) return 0;; esac
  main=${main:-${key%/.git}}
  parent=${main%/*}
  if [ "${parent:-/}" = "$base" ]; then scan_dir "$main"; fi   # a hidden folder, such as .bare
  case "$MAINS" in *"$nl$key$nl"*) return 0;; esac
  path=$(repo_name_path "$main" "$bare"); parent=${path%/*}
  home=$(phys_dir "${HOME:-/}")
  emit_row "$key" main "${path##*/}" "in $(HOME="$home" abbrev_path "${parent:-/}" 4096)" away '—' "$(count_stash "$dir")"
}

# scan_repos <dir> — emits one row per checkout or bare repo in the first level of <dir>, plus scan_worktrees' rows.
scan_repos() {
  local base="$1" d i nl=$'\n' done_keys
  local SEEN="$nl" MAINS="$nl" BRANCH STATE SYNC KEYS DIRS
  KEYS=(); DIRS=()
  base=$(phys_dir "$base") || return 0
  # Real folders first, so that a link to one of them is not listed again.
  for d in "${base%/}"/*/; do [ -L "${d%/}" ] || scan_dir "${d%/}"; done
  for d in "${base%/}"/*/; do [ ! -L "${d%/}" ] || scan_dir "${d%/}"; done
  scan_dir "$base"   # a bare repo with its worktrees inside

  done_keys=$nl; i=0
  while [ "$i" -lt "${#KEYS[@]}" ]; do
    d=${KEYS[$i]}
    case "$done_keys" in
      *"$nl$d$nl"*) ;;
      *) done_keys="$done_keys$d$nl"
         if [ -d "$d/worktrees" ]; then scan_worktrees "$d" "${DIRS[$i]}" "$base"; fi;;
    esac
    i=$((i+1))
  done
}

# draw_overview <title path> <max columns> — reads emit_row records on STDIN and prints the table and the summary.
# One process for the whole table: one per cell took longer than git itself.
draw_overview() {
  perl -COA -e "$_PERL_TEXT"'
    use strict; use warnings; use utf8;
    my ($path, $limit, $colour) = @ARGV;
    $path =~ s/[[:cntrl:]]/?/g;
    my @fields = split /\0/, do { local $/; <STDIN> } // "", -1;
    my (%repo, %count);
    while (@fields >= 7) {
      my ($key, $kind, @cells) = splice @fields, 0, 7;
      for (@cells) { utf8::decode($_); s/[[:cntrl:]]/?/g; }
      if ($kind eq "elsewhere") { $count{elsewhere} += $cells[0]; next; }
      my %row; @row{qw(name branch state sync stash)} = @cells;
      $count{$kind}++; $count{$row{state}}++;
      if ($kind eq "main") { $row{stash} ||= "—"; $repo{$key}{main} = \%row; }
      else { push @{$repo{$key}{linked}}, \%row; }
    }
    my $by_name = sub { lc $_[0]{name} cmp lc $_[1]{name} || $_[0]{name} cmp $_[1]{name} };
    my @rows;
    for my $key (sort { $by_name->($repo{$a}{main}, $repo{$b}{main}) || $a cmp $b } keys %repo) {
      my @linked = sort { $by_name->($a, $b) } @{$repo{$key}{linked} || []};
      $_->{tree} = "├ " for @linked;
      $linked[-1]{tree} = "└ " if @linked;
      push @rows, $repo{$key}{main}, @linked;
    }
    my %label = (clean => "✓ clean", dirty => "✗ dirty", unknown => "? unknown", away => "—");
    my %paint = (clean => 32, dirty => 31, unknown => 33);
    for (@rows) { $_->{tree} //= ""; $_->{paint} = $paint{$_->{state}}; $_->{state} = $label{$_->{state}} // $_->{state}; }

    my @columns = qw(name branch state sync stash);
    my %head = (tree => "", name => "REPO / WORKTREE", branch => "BRANCH", state => "STATE", sync => "SYNC", stash => "STASH");
    my %w;
    my $measure = sub {
      for my $c (@columns) {
        $w{$c} = 0;
        for (\%head, @rows) { my $n = width(($c eq "name" ? $_->{tree} : "") . $_->{$c}); $w{$c} = $n if $n > $w{$c}; }
      }
      # 4 columns of frame and 4 gaps of 2
      return $limit - 12 - $w{state} - $w{sync} - $w{stash};
    };
    my $room = $measure->();
    if ($w{name} + $w{branch} > $room) {
      $_->{sync} =~ s/^no upstream$/—/ for @rows;
      $room = $measure->();
    }
    if ($w{name} + $w{branch} > $room) {
      my $most = $room - ($w{branch} < 12 ? $w{branch} : 12);   # what the names may take from the branches
      my $fair = int(($room + 1) / 2);
      $fair = $room - $w{branch} if $w{branch} < $room - $fair;
      $fair = $w{name} if $w{name} < $fair;
      $most = $fair if $most < $fair;
      # Names that differ only where the middle is cut would look the same, so try other places to cut.
      my ($best, $names, $size) = (0);
      my %all = map { $_->{name} => 1 } @rows;
      TRY: for my $try ($fair, $most) {
        my $n = $try < width($head{name}) ? width($head{name}) : $try;
        for my $share (0.5, 0.35, 0.65, 0.2, 0.8) {
          my @cut = map { cut($_->{name}, $n - width($_->{tree}), $share) } @rows;
          my %different = map { $_ => 1 } @cut;
          ($best, $names, $size) = (scalar keys %different, \@cut, $n) if keys %different > $best;
          last TRY if $best == keys %all;
        }
      }
      $w{name} = $size;
      $w{branch} = $room - $size > 6 ? $room - $size : 6;
      $rows[$_]{name} = $names->[$_] for 0 .. $#rows;
      $_->{branch} = cut($_->{branch}, $w{branch}, 0.5) for @rows;
    }

    my $pad = sub { my ($s, $n) = @_; $n -= width($s); return $s . " " x ($n > 0 ? $n : 0); };
    my $tint = sub { my ($code, $s) = @_; return $colour && $code ? "\e[${code}m$s\e[0m" : $s; };
    my $none = "no git repos found here";
    my $title = "repos in " . cut($path, $limit > 34 ? $limit - 14 : 20, 0.5);
    my $inner = @rows ? 8 : width($none);
    if (@rows) { $inner += $w{$_} for @columns; }
    $inner = width($title) + 1 if $inner < width($title) + 1;
    print "┌─ $title ", "─" x ($inner - 1 - width($title)), "┐\n";
    if (@rows) {
      for my $row (\%head, @rows) {
        my @cells = map { $pad->(($_ eq "name" ? $row->{tree} : "") . $row->{$_}, $w{$_}) } @columns;
        my $line = $pad->(join("  ", @cells), $inner);
        if ($row->{paint}) { my $at = index $line, $row->{state}, length "$cells[0]  $cells[1]  "; substr($line, $at, length $row->{state}) = $tint->($row->{paint}, $row->{state}); }
        print "│ $line │\n";
      }
    } else {
      print "│ ", $tint->(33, $none), " " x ($inner - width($none)), " │\n";
    }
    print "└", "─" x ($inner + 2), "┘\n";
    exit unless @rows;

    my $of = sub { my ($n, $what) = @_; return "$n $what" . ($n == 1 ? "" : "s"); };
    my @summary = $of->($count{main}, "repo") . ($count{linked} ? " + " . $of->($count{linked}, "worktree") : "");
    push @summary, $of->($count{elsewhere}, "worktree") . " elsewhere" if $count{elsewhere};
    push @summary, ($count{dirty} // 0) . " dirty";
    push @summary, "$count{unknown} unknown" if $count{unknown};
    my $left = $limit - width(join(" · ", @summary, "scanned "));
    print join(" · ", @summary, "scanned " . cut($path, $left < 16 ? 16 : $left, 0.5)), "\n";
  ' "$1" "$2" "${COLOR:-0}"
}

# render_overview <dir> — prints the overview table of the repos and worktrees in <dir>. Read-only.
render_overview() { scan_repos "$1" | draw_overview "$(abbrev_path "$1" 4096)" "${MAX_WIDTH:-100}"; }

# init_style — sets global COLOR=1 unless NO_COLOR set or stdout is not a TTY.
init_style() {
  if [ -n "${NO_COLOR:-}" ] || [ ! -t 1 ]; then COLOR=0; else COLOR=1; fi
}
# init_width — sets global MAX_WIDTH: the terminal's width when stdout is one, else COLUMNS, else 100.
# Call it before other commands: newer bash versions set COLUMNS themselves after running one.
init_width() {
  local size=''
  MAX_WIDTH=100
  case "${COLUMNS:-}" in ''|0*|*[!0-9]*) ;; *) MAX_WIDTH=$COLUMNS;; esac
  [ -t 1 ] || return 0
  # Inside $( ) stdout is a pipe, so hand the terminal over as fd 3.
  { size=$(stty size <&3 2>/dev/null); } 3>&1
  case "${size#* }" in ''|0*|*[!0-9]*) ;; *) MAX_WIDTH=${size#* };; esac
}
# paint <name> <text> — wraps text in ANSI when COLOR=1, else returns text unchanged.
paint() {
  if [ "${COLOR:-0}" = "1" ]; then
    local code
    case "$1" in red) code=31;; green) code=32;; yellow) code=33;; *) code=0;; esac
    printf '\033[%sm%s\033[0m' "$code" "$2"
  else
    printf '%s' "$2"
  fi
}

if [ "${BASH_SOURCE[0]:-$0}" = "${0}" ]; then main "$@"; fi

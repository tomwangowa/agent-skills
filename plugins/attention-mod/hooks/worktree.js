/**
 * The one read-only git call the panel makes. The three lines it prints are the git dir, the common dir and the
 * branch, in that order; --no-optional-locks keeps the read from taking index locks. --path-format=absolute makes both
 * directories absolute: from a subdirectory git prints the common dir relative (../.git), and that cannot be compared.
 */
export const GIT_ARGS = Object.freeze(['git', '--no-optional-locks', 'rev-parse', '--path-format=absolute', '--git-dir', '--git-common-dir', '--abbrev-ref', 'HEAD']);

/** Long enough for a healthy repository, short enough that a slow git cannot hold up the timer. */
export const GIT_TIMEOUT_MS = 2000;

/** A read that could not finish: the row stays and says so, rather than disappearing. */
export const FAILED_READ = Object.freeze({state: 'unreadable', branch: null, detached: false, commonDir: null});

/** git prints `/…` on macOS and Linux, and `C:/…` or `//host/…` on Windows. */
const isAbsolute = dir => /^(?:\/|[A-Za-z]:\/)/.test(dir ?? '');

/**
 * Turns git's output into a read. A linked worktree has its own git dir, which differs from the common dir; the main
 * checkout's two are the same. Exit 128 is either "not a repository" (nothing printed) or a repository with no commit
 * yet (git prints both directories before it fails on HEAD).
 */
export function parseWorktree(stdout, exitCode) {
  // Only the first three lines are read, so a trailing newline or extra output changes nothing.
  const [gitDir, commonDir, branch] = String(stdout).split('\n');
  if (exitCode === 128) {
    // commonDir stays null for both, so Quick Notes keeps keying these directories by their path.
    return {state: isAbsolute(gitDir) ? 'unborn' : 'not-git', branch: null, detached: false, commonDir: null};
  }
  if (exitCode !== 0) return FAILED_READ;
  // A relative directory means git did not apply --path-format=absolute. Reading it as a path would mislabel the
  // checkout, so the row says unreadable instead.
  if (!isAbsolute(gitDir) || !isAbsolute(commonDir) || !branch) return FAILED_READ;
  const detached = branch === 'HEAD';
  return {state: gitDir === commonDir ? 'main' : 'linked', branch: detached ? null : branch, detached, commonDir};
}

const NO_BRANCH = {unreadable: '無法讀取', 'not-git': '不是 git 資料夾', unborn: '尚無 commit'};

const branchName = read => read.detached ? '分離 HEAD' : read.branch;

/**
 * The 工作樹 row for the current directory, or null before there is anything to say. A read taken in another directory
 * says nothing about this one, so it shows the waiting label instead of the old branch.
 */
export function worktreeView(read, currentCwd) {
  if (!read || !currentCwd) return null;
  if (read.cwd !== currentCwd) return {path: currentCwd, branch: '待下一回合更新'};
  return {path: currentCwd, branch: NO_BRANCH[read.state] ?? branchName(read)};
}

/** The branch for the folded row: only a name read in this directory, never a label standing in for one. */
export function rowBranch(read, currentCwd) {
  if (!read || read.cwd !== currentCwd || NO_BRANCH[read.state]) return null;
  return branchName(read);
}

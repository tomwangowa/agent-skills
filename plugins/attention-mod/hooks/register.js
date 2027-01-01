import {createState, reduceState, boundedText, UNKNOWN_SESSION, BETWEEN_SESSIONS} from './state.js';
import {buildSnapshot} from './snapshot.js';
import {parseSummary, summarySystemPrompt, unwrapSummaryJson} from './summary.js';
import {createSchedule, claimSnapshot, settleRequest} from './scheduler.js';
import {paneRows, inlineFields, footerNotes, sectionById, inputRowNodes, collapsedLine, pageFromArgs, pageSections} from './view.js';
import {colorFor, settingsFrom, resolveBackground, activeTheme, toneColor} from './theme.js';
import {VERSION} from './meta.js';
import {entryFromAppend, OBSERVED_DOORS, SUMMARY_DOORS} from './inputs.js';
import {buildTeamsLink, composeMessage, parseRecipient, recipientStatus, SETUP_STEPS, SETUP_HEADLINE, SETUP_COPY_HINT} from './feedback.js';
import {GIT_ARGS, GIT_TIMEOUT_MS, FAILED_READ, parseWorktree, worktreeView, rowBranch} from './worktree.js';
import {noteEnded, agentsView} from './agents.js';
import {EMPTY_TOKENS, addUsage, contextFill, shortModel} from './usage.js';
import {statusSegments, segmentsAnsi, segmentsText, stripControls, styleRow} from './statusline.js';
import {previewModel} from './preview.js';
import {startupView} from './ui-state.js';
import {createNotes, keyFor, draftKey, isDraftOf, entryOf, beginRead, loaded, loadFailed, editSeen, afterEnter, observed, pickSeen, keepMine, keepTheirs, raiseWaiting, isKept, nextStep, saved, draftSaved, writeFailed, NOTE_LIMIT, RETRY_MS} from './notes.js';
import {layoutRequest, acceptedLayout} from './markdown.js';

// How long the start waits for the stored view and Claude Code's theme together. A `$` call has no limit of its own.
const STARTUP_WAIT_MS = 2000;
// How long one store call of the note may take. A `$` call has no limit of its own, and the ones behind it wait.
const STORE_WAIT_MS = 3000;
// How long the end of a session waits for a note that is not in the store yet.
const NOTE_END_WAIT_MS = 1000;

let state = createState(UNKNOWN_SESSION);
const schedule = createSchedule();
let sequence = 0;
let timer = null;
let reading = false;
// closed, collapsed, page and parked are the view: they survive /clear and resume, and saveUi keeps them across a reload.
let closed = false;
let collapsed = false;
// Which page the panel shows (1 to 4).
let page = 1;
// Dock only: the dock cannot shrink, so folding it closes the pane and draws a one-line row in the status line instead.
let parked = false;
// Where those four values come from: null while they are only the initial ones, 'stored' once the start has read them,
// 'person' once someone changed them, after which the start neither replaces them nor opens the panel.
let viewFrom = null;
// Tick counts that decide between the coloured row and the plain-text stand-in; see syncParkedStatus.
let parkedTick = 0;
let rowDrawnTick = -Infinity;
let statusPinned = false;
// The tick on which the status line hook cleared the pinned text, until the next tick has cleared it once more.
let clearedInDrawAt = null;
let now = 0;
let endingSessionId = null;
let reconnecting = null;
// Feedback form: memory-only. A reload or any session-reset (/clear, resume, end) starts it closed again.
const closedFeedback = () => ({open:false, draft:'', link:null, copied:null, empty:false});
let feedback = closedFeedback();
// Teams account of whoever receives feedback; set per install so no address lives in this public repo.
let recipient = null;
// Why there is no recipient, so an unset value and a mistyped one get different guidance.
let recipientNotice = 'unset';
// The appearance settings, and Claude Code's own theme as last read: null until a read succeeds, which counts as dark.
let settings = settingsFrom();
let claudeTheme = null;
// The theme read under way, shared by everyone who asks meanwhile.
let themeRead = null;
// The Theme page's write: one at a time, and why the last one failed, shown under that theme.
let applying = false;
let applyError = null;
// The worktree read and the directory it was taken in; null hides the row. Reads run one at a time (readBranch).
let worktreeRead = null;
let branchInFlight = false;
// A trigger that arrived mid-read; the read runs again once the current one lands, so no trigger is lost.
let branchPending = false;
// The directory as the last tick saw it, so a read taken in another directory shows as waiting.
let cwdNow = null;
let cwdInFlight = false;
// The subagent list as the last tick saw it: null hides the section, {failed} shows it as unreadable.
let agentsRead = null;
let agentsInFlight = false;
let agentsStartedAt = null;
// agent.list has no end time, so each ended subagent is stamped when a poll first sees it ended.
let endedAt = new Map();
// Memory only: whether the subagent rows are expanded. A reload collapses them again.
let agentsExpanded = false;
// Page two's read-only session facts. Model and usage are read every five ticks, the permission mode every tick;
// effort and the token totals are taken from turn.step.
let session = {model:null, named:null, effort:null, rateLimits:null, skills:null, mcpTools:null, mode:null, context:null, cost:null, tokens:EMPTY_TOKENS};
let sessionInFlight = false;
let modeInFlight = false;
// Memory only, like agentsExpanded: the permission setting help starts closed.
let permissionExpanded = false;
let ticks = 0;
// Quick Notes: the note on screen, and the directory read that picked its key. The key is the git common dir, so every
// worktree of a repository shares one note; a directory outside git keys by its path.
let notes = createNotes();
let keyRead = null;
// The last piece of store work of the note still under way, null when there is none; see inTurn.
let noteQueue = null;
// The last press of the copy button: the note it was for, and how it ended, null while the model is still at it.
let noteCopy = null;
// Whether the last pane drawing was a full one, not the folded inline pane, which shows no page.
let unfolded = true;
const sourceId = () => `e${state.epoch}-s${++sequence}`;
const apply = event => {
  state = reduceState(state, event);
  if (event.type === 'session-reset') {
    feedback = closedFeedback();
    // These belong to the conversation that set them; the next request and the next read report the new ones.
    session = {...session, effort:null, context:null, cost:null, tokens:EMPTY_TOKENS};
  }
};

/** Keep observation failures from changing the caller's result. */
function redraw($) {
  try { $.ui.invalidate('ui.render'); } catch {}
  if (parked) syncParkedStatus($);
}

/**
 * Stores the view, because changing a setting reloads the mod. A failed write only costs the view on the next reload.
 * A view still unknown is stored as closed: after /clear this may be all the next reload finds, and storing the initial
 * view would open a panel the person had closed.
 */
async function saveUi($) {
  try { await $.state.set({plugin:'attention-mod', key:'ui'}, {parked, closed: closed || viewFrom === null, collapsed, page}); } catch { /* The view on screen is unaffected. */ }
}

/** Stores a view the person just chose. From here on a stored view that arrives late is out of date. */
function viewChanged($) {
  viewFrom = 'person';
  void saveUi($);
}

/** What an earlier load stored of the view. Never rejects: a failure is an answer too, and startupView weighs it. */
async function readUi($) {
  try {
    const {value} = await $.state.get({plugin:'attention-mod', key:'ui'});
    return value === undefined ? {kind:'none'} : {kind:'stored', value};
  } catch { return {kind:'failed'}; }
}

/** Resolves once `work` has, or after `ms` when it takes longer. `work` must not reject. */
function settledWithin($, work, ms) {
  return new Promise(resolve => {
    const deadline = $.clock.after(ms, resolve);
    void work.then(() => { deadline.cancel(); resolve(); });
  });
}

/**
 * Takes over the stored view the moment it is read, on time or late, so nothing the person does meanwhile starts from
 * the initial values. Opening the panel is left to openAtStart, which may still have to wait for the theme.
 */
function landView($, read, {late, startedIn}) {
  // The person got there first, so the stored view is out of date.
  if (viewFrom !== null) return;
  const rebound = state.sessionId !== startedIn;
  ({parked, closed, collapsed, page} = startupView(read, {late, rebound}));
  viewFrom = 'stored';
  if (read.kind === 'stored') {
    // The person was looking at these values a moment ago, so they do not wait for the fifth tick.
    void refreshSession($);
    // The session bound meanwhile has only a stand-in for this view.
    if (late || rebound) void saveUi($);
  }
  if (parked) {
    // The status line gets its two ticks from now, not from a start that is long past.
    parkedTick = ticks;
    rowDrawnTick = -Infinity;
    // An earlier load may have pinned the plain-text row, and only this one is left to clear it.
    try { $.ui.status(undefined); } catch { /* The next pin replaces it. */ }
  }
  redraw($);
}

/** Opens the panel if the view just read had it open. A view the person has changed since is already as they want it. */
async function openAtStart($, isInteractive) {
  if (viewFrom === 'stored' && !closed && !parked && state.enabled && isInteractive) await openPanel($);
}

function openPanel($) {
  return $.ui.open({id:'attention-mod', title:`你到底在忙什麼 v${VERSION}`, rows:18, columns:48});
}

/** The theme for one placement: the dock follows Claude Code's own background, everything else the terminal's. */
function themeFor(placement) {
  const {background, dock} = resolveBackground(settings.background, claudeTheme);
  return activeTheme(settings, background, placement === 'dock' ? dock : background);
}

/**
 * Claude Code's theme, read from its /config row. A failed read keeps the last one. Callers share the read under way
 * instead of skipping it, so whoever waits for the theme really has it; a read that hangs holds back no other value.
 */
function readClaudeTheme($) {
  if (!themeRead) themeRead = loadClaudeTheme($).finally(() => { themeRead = null; });
  return themeRead;
}

async function loadClaudeTheme($) {
  try {
    const rows = await $.config.list();
    claudeTheme = rows.find(row => row.key === 'theme')?.value ?? null;
    redraw($);
  } catch { /* Keep the last theme. */ }
}

/** The values of the folded row, shared by the status line, the narrow folded pane and the plain-text stand-in. */
function statusFacts() {
  return {
    waiting: state.waits.length ? collapsedLine(paneRows(state, now)).text : null,
    model: shortModel(session.model, session.named), effort: session.effort,
    branch: rowBranch(worktreeRead, cwdNow), cwd: cwdNow,
    percent: session.context?.percent ?? null, rateLimits: session.rateLimits, cost: session.cost,
  };
}

/**
 * While parked, exactly one of two forms is on screen. When the status line hook drew the row within the last tick, any
 * pinned text is cleared. When it has not drawn for two ticks (no status line on this surface, managed settings, or no
 * spare row) the same fields are pinned as plain text.
 */
function syncParkedStatus($) {
  try {
    // A clear made while drawing returns nothing, so an engine that ignored it would leave both forms on screen.
    if (clearedInDrawAt !== null && ticks > clearedInDrawAt) {
      clearedInDrawAt = null;
      if (!statusPinned) $.ui.status(undefined);
    }
    if (ticks - rowDrawnTick <= 1) clearPinned($);
    else if (ticks - parkedTick >= 2) {
      // No plugin name here: the host prefixes the line with it.
      $.ui.status(segmentsText(statusSegments(statusFacts(), {hint:true}), themeFor('row')));
      statusPinned = true;
    }
  } catch { /* A failed status line must not disturb the caller. */ }
}

/** Removes the plain-text stand-in, if this mod pinned one. */
function clearPinned($) {
  if (!statusPinned) return;
  try { $.ui.status(undefined); statusPinned = false; }
  catch { /* The next tick tries again. */ }
}

/** Close the pane like a native × (so updates do not reopen it) and leave the one-line row behind. */
async function park($) {
  parked = true;
  clearedInDrawAt = null;
  parkedTick = ticks;
  rowDrawnTick = -Infinity;
  viewChanged($);
  void refreshSession($);
  redraw($);
  try { await $.ui.close({id:'attention-mod'}); } catch { /* A refused close leaves the pane open beside the status. */ }
}

/** Restore only an unchanged, empty generation; messages lack stable IDs. */
async function restore($) {
  if (reading || state.sources.length) return;
  reading = true;
  const epoch = state.epoch;
  try {
    const messages = await $.session.messages();
    if (!Array.isArray(messages) || state.epoch !== epoch || state.sources.length || !state.enabled) return;
    const rows = messages.filter(m => !/^\s*<(command-name|local-command|system-reminder)/.test(m.text ?? '')).slice(-64);
    const lastUser = rows.map(m => m.role === 'user' && m.text?.trim() && !m.toolResults?.length && !/^<(command-name|local-command|system-reminder)/.test(m.text) ? 'goal' : '').lastIndexOf('goal');
    const selected = rows;
    for (const message of selected) {
      if (message.text?.trim()) {
        const id = sourceId();
        if (selected.indexOf(message) === lastUser) state = {...state, goalId:id};
        apply({type:'source', source:{id, role:message.role, phase:selected.indexOf(message) < lastUser ? 'earlier-turn' : 'current-turn', text:message.text, at:now}});
      }
      for (const result of message.toolResults ?? []) apply({type:'source', source:{id:sourceId(), role:'tool', text:safeText(result), at:now}});
    }
  } catch { /* The live stream can recover even when transcript reads fail. */ }
  finally {
    reading = false;
    if (state.enabled && state.epoch !== epoch && !state.sources.length) void restore($);
  }
}

/** Run independently of event/render hooks; the lock spans session resets. */
async function summarize($) {
  if (!state.enabled || reading || schedule.inFlight) return;
  try {
    now = await $.clock.now();
    if (!state.enabled || schedule.inFlight) return;
    const snapshot = buildSnapshot(state, [], now);
    if (!snapshot) return;
    const token = claimSnapshot(schedule, snapshot, now);
    if (!token) return;
    try {
      const response = await $.model.complete({model:'haiku', system:summarySystemPrompt(), prompt:snapshot.prompt, maxTokens:512, timeoutMs:15000});
      const summary = response.isAnswered ? parseSummary(unwrapSummaryJson(response.text), snapshot) : null;
      if (!state.enabled || state.sessionId !== snapshot.sessionId || state.epoch !== snapshot.epoch) return;
      if (summary) state = {...state, summary, summaryRevision:snapshot.revision, snapshotAt:snapshot.capturedAt, summaryError:null};
      else state = {...state, summaryError:'unanswered-or-invalid'};
    } catch {
      if (state.enabled && state.sessionId === snapshot.sessionId && state.epoch === snapshot.epoch) state = {...state, summaryError:'request-failed'};
    } finally { settleRequest(schedule, token); redraw($); }
  } catch { /* A refused clock call must not escape an unawaited timer. */ }
}

/**
 * One git read at a time, so a hung read cannot pile up calls. A trigger that lands mid-read is remembered and runs
 * once the read finishes, so a turn that began after a cd is not left showing the old directory. A result that lands
 * after a session reset is dropped, and the read runs again for the session now bound.
 */
async function readBranch($) {
  if (branchInFlight) { branchPending = true; return; }
  branchInFlight = true;
  branchPending = false;
  const {epoch, sessionId} = state;
  let stale = false;
  try {
    const read = await branchRead($);
    stale = state.epoch !== epoch || state.sessionId !== sessionId;
    // The same read also picks the note's key: it is the directory the session is in now.
    if (!stale) { worktreeRead = read; keyRead = read; bindNotes($); }
  } catch { /* A read that cannot run leaves the last result in place. */ }
  finally {
    branchInFlight = false;
    const again = stale || branchPending;
    branchPending = false;
    if (again && state.enabled) void readBranch($);
    redraw($);
  }
}

/** The worktree read for the current directory; null when there is no directory to read. */
async function branchRead($) {
  const cwd = await $.session.cwd().catch(() => null);
  if (!cwd) return null;
  try {
    const result = await $.process.run(GIT_ARGS, {cwd, timeoutMs: GIT_TIMEOUT_MS});
    return {cwd, ...parseWorktree(result.stdout, result.exitCode)};
  } catch {
    return {cwd, ...FAILED_READ};
  }
}

/**
 * Once a second: the directory and the subagent list. Each has its own in-flight flag, so one hung call holds back
 * only itself. A subagent call still unanswered after the git budget counts as unreadable, not as the last list.
 */
async function refreshPanel($) {
  if (!modeInFlight) {
    modeInFlight = true;
    let mode = null;
    try { mode = (await $.state.get({plugin:'engine', key:'mode'})).value ?? null; }
    catch { /* An unreadable mode shows as 未知 rather than the last one. */ }
    session = {...session, mode};
    modeInFlight = false;
  }
  if (!cwdInFlight) {
    cwdInFlight = true;
    try {
      cwdNow = await $.session.cwd();
      // Checked here, right after the fresh directory lands: a check on the tick would compare a directory one tick old.
      if (cwdNow && cwdNow !== keyRead?.cwd) void readKey($);
    }
    catch { cwdNow = null; }
    finally { cwdInFlight = false; }
  }
  if (!agentsInFlight) {
    agentsInFlight = true;
    agentsStartedAt = now;
    try {
      const list = await $.agent.list();
      // The host always answers with an array; null is the fixture default that hides the section.
      if (list === null) agentsRead = null;
      else { endedAt = noteEnded(endedAt, list, now); agentsRead = {list}; }
    }
    catch { agentsRead = {failed:true}; }
    finally { agentsInFlight = false; agentsStartedAt = null; }
  } else if (now - agentsStartedAt >= GIT_TIMEOUT_MS) {
    agentsRead = {failed:true};
  }
}

/**
 * Model and usage for page two and Claude Code's theme, read every five ticks. All are read-only, and the usage read asks for the summary
 * breakdown, which is estimated locally and sends nothing. A read that throws keeps the value it had.
 */
async function refreshSession($) {
  if (sessionInFlight) return;
  sessionInFlight = true;
  try {
    // Await first, then merge: `{...session, x: await read}` copies session before the wait and would put back
    // whatever changed meanwhile, such as the token totals.
    try { const model = await $.session.model(); session = {...session, model}; }
    catch { /* Keep the last model. */ }
    try {
      const usage = await $.session.usage({breakdown:'summary'});
      const skills = usage.context?.breakdown?.skills;
      // One entry per MCP tool, not per server, so the row counts tools.
      const mcpTools = usage.context?.breakdown?.mcpTools;
      const named = {id: usage.context?.breakdown?.model, label: usage.context?.breakdown?.modelLabel};
      session = {...session, named, context: contextFill(usage.context), cost: usage.cost ?? null, rateLimits: usage.rateLimits, skills: skills ? {loaded: skills.includedSkills, total: skills.totalSkills} : null, mcpTools: Array.isArray(mcpTools) ? mcpTools.length : null};
    }
    catch { /* Keep the last usage reading. */ }
    // Not awaited: page two must go on updating while the theme read hangs.
    void readClaudeTheme($);
  } finally { sessionInFlight = false; }
}

/**
 * The read for a directory the session has moved to since the last one. It picks the note's key and the branch, so a cd
 * in the middle of a long turn does not leave the row without a branch until the turn ends. It shares readBranch's
 * one-read-at-a-time gate.
 */
async function readKey($) {
  if (branchInFlight) return;
  branchInFlight = true;
  const {epoch, sessionId} = state;
  try {
    const read = await branchRead($);
    // A read of a directory the session has left again is dropped whole: the last read may still fit the directory it
    // is back in, and if not, the next tick reads the new one.
    const left = cwdNow && read?.cwd !== cwdNow;
    if (!left && state.epoch === epoch && state.sessionId === sessionId) { worktreeRead = read; keyRead = read; bindNotes($); }
  }
  catch { /* A read that cannot run leaves the note and the row as they were. */ }
  finally {
    branchInFlight = false;
    // A turn that started during this read still needs its own worktree read.
    if (branchPending && state.enabled) void readBranch($);
    redraw($);
  }
}

/**
 * Runs the note's store work one piece at a time, so a read that began before a write can never land after it and put
 * the older text back. Typing and button presses change `notes` at once, outside the queue, so work that waited merges
 * into the note as it is then. Idle work starts right away. `work` must not reject.
 */
function inTurn($, work) {
  const run = (noteQueue ? noteQueue.then(work) : work()).finally(() => redraw($));
  const tail = run.then(() => { if (noteQueue === tail) noteQueue = null; });
  noteQueue = tail;
  return run;
}

/**
 * The answer of a store call, or a rejection when it takes too long, so that one call without an answer does not hold
 * back every save after it. A write that lands late loses nothing: it was still bound to its version. The next try
 * finds its own text there, or, when the person typed on meanwhile, shows that earlier text as the other side.
 */
function inTime($, call) {
  return new Promise((resolve, reject) => {
    let deadline = null;
    // First, so the call's own rejection is handled even when no timer can be set.
    void call.then(resolve, reject).then(() => deadline?.cancel());
    deadline = $.clock.after(STORE_WAIT_MS, () => reject(new Error('the store did not answer')));
  });
}

/** Whether the note on screen belongs to another directory than the last read one. An unreadable directory has no note. */
function keyMoved() {
  if (!keyRead) return false;
  const want = wantedKey();
  return want !== notes.key || (want === null && notes.status !== 'read-failed');
}

function wantedKey() {
  return keyRead.state === 'unreadable' ? null : keyFor(keyRead);
}

/** Puts the note under the key the directory read picked. */
function bindNotes($) {
  if (keyMoved()) void inTurn($, () => switchNote($));
}

/**
 * The text goes to the store under its own key before the switch. When it cannot (the write fails, or it is too long),
 * the note stays on screen with its notice.
 */
async function switchNote($) {
  if (!keyMoved() || (notes.saveError === 'failed' && now < notes.retryAt)) return;
  if (!await putAway($) || !keyMoved()) return;
  const want = wantedKey();
  if (want === null) { notes = loadFailed(createNotes()); return; }
  notes = beginRead(want);
  redraw($);
  await loadNote($);
}

/** Reads the note, and the texts of conflicts that sessions left unsettled. The input mounts only once all are in hand. */
async function loadNote($) {
  // A second press of retry: the note is here already, and may have been typed in since.
  if (notes.status !== 'reading') return;
  const {key} = notes;
  try {
    const entry = entryOf(await inTime($, $.store.get(key, {isVersioned:true})));
    const drafts = [];
    if (entry) {
      for (const at of (await inTime($, $.store.keys())).filter(k => isDraftOf(k, key))) {
        const draft = entryOf(await inTime($, $.store.get(at, {isVersioned:true})));
        // Version 0: another session settled it since the keys were listed.
        if (draft && draft.version !== 0) drafts.push({key:at, ...draft});
      }
    }
    notes = loaded(notes, entry, drafts);
  }
  catch { notes = loadFailed(notes); }
  await settleNote($, false);
}

/**
 * Writes `text` under `key` only over the entry `known`; null removes the key. Returns {landed} with the new entry, or
 * {found} with the entry that is there instead, null when that is not text. A miss that finds `text` itself counts as
 * landed: an earlier try got there after all. The types allow a version to move with no write behind it, so a miss whose
 * text is still the known one is tried again.
 */
async function replaceEntry($, key, text, known) {
  let from = known.version, found = null;
  for (let tries = 0; tries < 3; tries += 1) {
    const {isSet, isDeleted, version} = text === null
      ? await inTime($, $.store.delete(key, {ifVersion:from}))
      : await inTime($, $.store.set(key, text, {ifVersion:from}));
    if (isSet || isDeleted) return {landed:{text:text ?? '', version}};
    found = entryOf(await inTime($, $.store.get(key, {isVersioned:true})));
    if (found && (text === null ? found.version === 0 : found.version !== 0 && found.text === text)) return {landed:found};
    if (found?.text !== known.text) break;
    from = found.version;
  }
  return {found};
}

/** Does everything nextStep asks for, one write after another. The bound only keeps a store that never rests from holding the queue. */
async function settleNote($, force) {
  for (let pass = 0; pass < 8; pass += 1) {
    const step = nextStep(notes, now, force);
    if (step === 'none') return;
    if (step === 'refuse') { notes = {...notes, saveError:'too-long'}; return; }
    if (step === 'raise') { notes = raiseWaiting(notes); continue; }
    try {
      if (step === 'save') await saveNote($);
      else if (step === 'draft') await writeDraft($);
      else await dropDraft($);
    } catch {
      // The note itself is safe while a settled draft waits to be removed, so that failure is not shown.
      notes = step === 'drop' ? {...notes, retryAt:now + RETRY_MS} : writeFailed(notes, now);
      return;
    }
  }
}

/** A write that misses means another session saved first; what it saved decides whether there is a conflict. */
async function saveNote($) {
  // A cleared note is deleted, so the store never keeps an empty string for it.
  const {landed, found} = await replaceEntry($, notes.key, notes.text === '' ? null : notes.text, notes.base);
  if (landed) { notes = saved(notes, landed); return; }
  if (!found) throw new Error('the stored note is not text');
  notes = observed(notes, found);
}

/** Keeps this session's side of a conflict in the store. An empty text is a side too, so it is stored as it is. */
async function writeDraft($) {
  // Noted before the write, so a try that fails is repeated under the same key and leaves no second copy behind.
  const draft = notes.draft ?? {key:draftKey(notes.key, Math.random().toString(36).slice(2)), text:null, version:0};
  notes = {...notes, draft};
  const {landed} = await replaceEntry($, draft.key, notes.text, draft);
  // A miss: another session took that draft over or settled it. The next pass writes this text under a key of its own.
  notes = landed ? draftSaved(notes, {key:draft.key, ...landed}) : {...notes, draft:null};
}

/** Removes the draft of a settled conflict, unless another session has put a different text there: that one is not settled. */
async function dropDraft($) {
  await replaceEntry($, notes.draft.key, null, notes.draft);
  notes = {...notes, draft:null};
}

/**
 * Before the note leaves the screen for good (another directory, the end of the session, a reload): whether the store
 * now holds all of it. The draft is written again even when it looks kept, because another session may have settled it;
 * a borrowed one is not, because settling it there was the person's choice about the only text there is.
 */
async function putAway($) {
  await settleNote($, true);
  if (notes.theirs && isKept(notes) && !notes.borrowed) {
    try { await writeDraft($); }
    catch { notes = writeFailed(notes, now); return false; }
    await settleNote($, true);
  }
  return isKept(notes);
}

/** Whether leaving the note as it is could cost the person a text. */
const atRisk = () => !isKept(notes) || notes.theirs !== null;

/** Takes in what other sessions saved. A read that fails changes nothing: the next one is a second away. */
async function followNote($) {
  if (notes.status !== 'ready') return;
  try {
    const entry = entryOf(await inTime($, $.store.get(notes.key, {isVersioned:true})));
    if (entry) notes = observed(notes, entry);
  } catch { /* The text on screen is still what this session knows. */ }
  await settleNote($, false);
}

/**
 * Copies the note as Markdown laid out by haiku, or as it is when the layout cannot be trusted. This press is the only
 * thing that sends the note to a model. One request at a time: a second press would only pay for the same answer.
 */
async function copyNote($, {key, text}, surface) {
  if (noteCopy?.outcome === null) return;
  noteCopy = {key, text, outcome:null};
  redraw($);
  let layout = null, isCopied = false;
  try {
    const {system, prompt, maxTokens, timeoutMs} = layoutRequest(text);
    // Spelled out, so the calls inventory of `claude plugin validate` can tell that no conversation goes along.
    const response = await $.model.complete({model:'haiku', system, prompt, maxTokens, timeoutMs, effort:'low'});
    layout = acceptedLayout(text, response, maxTokens);
  } catch { /* A refused request leaves the note itself to copy. */ }
  try { ({isCopied} = await $.ui.copy({text:layout ?? text, surface})); } catch { /* Shown as not copied. */ }
  // The message stays until the next edit, also when the note was edited while the model was at it. In another project
  // meanwhile, it waits for the person to come back.
  noteCopy = {key, text:notes.key === key ? notes.text : text, outcome:!isCopied ? 'refused' : layout === null ? 'plain' : 'markdown'};
  redraw($);
}

/** Once a second. Other sessions are followed only while the page is on screen; a queue still busy is left to finish. */
function tickNotes($) {
  if (noteQueue) return;
  if (keyMoved()) { bindNotes($); return; }
  void inTurn($, async () => {
    await settleNote($, false);
    if (page === 4 && unfolded && !closed && !parked) await followNote($);
  });
}

/**
 * Leaving Quick Notes saves what is typed there, so that text does not wait on a timer for a page nobody shows.
 * Opening it reads the note again, because it is not followed while another page is on screen.
 */
function setPage($, next) {
  if (page === 4 && next !== 4) void inTurn($, () => settleNote($, true));
  if (next === 4 && notes.status === 'ready') void inTurn($, () => followNote($));
  page = next;
  viewChanged($);
  redraw($);
}

/**
 * Sets one theme setting for the person who pressed the button. A write that lands reloads the mod before it resolves,
 * so what must outlive the reload is stored first, and a note that cannot be stored stops the write.
 */
async function applyTheme($, field, name) {
  if (applying) return;
  applying = true;
  applyError = null;
  const fail = reason => { applyError = {name, reason}; };
  try {
    await saveUi($);
    // A busy queue may be held up, and the person should not wait for it without a word.
    if (atRisk() && (noteQueue || !await inTurn($, () => putAway($)))) {
      // With no error the text is only on its way to the store; page four would have nothing to put right.
      fail(notes.saveError === null ? 'Quick Notes 正在存檔，請再按一次「套用」' : 'Quick Notes 有文字還沒存好，先到 /attention 4 處理');
      return;
    }
    const {deny} = await $.config.set({key:`attention-mod.${field}`, value:name});
    if (deny !== undefined) fail(stripControls(deny));
  }
  catch { fail('無法寫入設定'); }
  finally { applying = false; redraw($); }
}

/** The retry on a read failure: the note again, or the directory again when no key was ever picked. */
function retryNotes($) {
  if (notes.status !== 'read-failed') return;
  if (!notes.key) { void readKey($); return; }
  notes = beginRead(notes.key);
  void inTurn($, () => loadNote($));
  redraw($);
}

/** Start one timer; neither tick nor UI awaits the model. */
function startTimer($) {
  if (timer) return;
  timer = $.clock.every(1000, () => {
    void reconnect($);
    if (!state.enabled) return;
    now += 1000;
    ticks += 1;
    redraw($);
    void refreshPanel($);
    if (ticks % 5 === 0) void refreshSession($);
    tickNotes($);
    void summarize($);
  });
}

/**
 * Clear/resume/fork emit no event a user-tier plugin is sure to hear (managed machines route classic.* past
 * it), so the native ID is the signal: after a session.end, wait for it to change; otherwise a change without
 * an end (fork) is a new conversation and resets like one.
 */
function reconnect($) {
  // Callers that must see the new binding (a prompt) await the check already in flight.
  if (!reconnecting) reconnecting = rebind($).finally(() => { reconnecting = null; });
  return reconnecting;
}

async function rebind($) {
  if (endingSessionId === null && !state.enabled) return;
  const epoch = state.epoch;
  try {
    const sessionId = await $.session.id();
    if (state.epoch !== epoch) return;
    if (!state.enabled) {
      if (sessionId === endingSessionId) return;
      state = {...state, sessionId, enabled:true};
      endingSessionId = null;
    } else {
      // Unbound until session.start has read the ID; nothing to compare against yet.
      if (state.sessionId === UNKNOWN_SESSION || sessionId === state.sessionId) return;
      apply({type:'session-reset', sessionId, at:await $.clock.now()});
    }
    // /clear empties $.state, so the view on screen is stored again for the next reload.
    void saveUi($);
    // /clear emits no session.start, so the newly bound conversation takes its branch read here.
    void readBranch($);
    void restore($);
    redraw($);
  } catch { /* Keep waiting rather than restoring the ending conversation. */ }
}

/**
 * Register passive observers and the attention panel. What it observes stays in memory; only the view ($.state) and
 * Quick Notes ($.store) are stored.
 */
export function register(on, options) {
  recipient = parseRecipient(options?.feedbackRecipient);
  recipientNotice = recipientStatus(options?.feedbackRecipient);
  settings = settingsFrom(options);
  on('session.start', async ($, e, next) => {
    const result = await next(e);
    try {
      state = {...state, sessionId:await $.session.id(), enabled:true};
      endingSessionId = null;
      // Noted before the next wait: a /clear from here on leaves only a stand-in of the stored view.
      const startedIn = state.sessionId;
      now = await $.clock.now();
      if (state.inputsSince === null) state = {...state, inputsSince:now};
      await $.command.register({name:'attention', description:'開啟目前工作脈絡面板；/attention 1–4 切頁', immediate:true});
      startTimer($);
      void restore($);
      void readBranch($);
      // Both come before the panel opens: a folded or closed one must not open, and an open one must not flash the wrong
      // colours. They share one wait; after it the panel opens in the dark shades, but never while the view is unknown.
      let late = false;
      const view = readUi($).then(read => landView($, read, {late, startedIn}));
      await settledWithin($, Promise.all([view, readClaudeTheme($)]), STARTUP_WAIT_MS);
      late = true;
      if (viewFrom !== null) await openAtStart($, e.isInteractive);
      else void view.then(() => openAtStart($, e.isInteractive)).catch(() => { /* A refused open leaves the panel closed. */ });
    } catch { /* Panel setup cannot block the main session. */ }
    return result;
  });
  on('session.end', async ($, e, next) => {
    // Invalidate before awaiting downstream work, so late responses cannot land.
    apply({type:'session-reset', sessionId:BETWEEN_SESSIONS, at:now});
    state = {...state, enabled:false};
    endingSessionId = ['clear','resume'].includes(e.reason) ? e.sessionId : null;
    if (!['clear','resume'].includes(e.reason)) { timer?.cancel(); timer = null; }
    // Show the reset now; the new conversation is bound when its ID appears.
    redraw($);
    // The last second of typing is saved here. It is waited for, because a save that misses goes on to keep both texts.
    if (atRisk()) await settledWithin($, inTurn($, () => putAway($)), NOTE_END_WAIT_MS);
    return next(e);
  });
  on('prompt.submit', async ($, e, next) => {
    const result = await next(e);
    if ('drop' in result) return result;
    if (!['composer','bridge','sdk'].includes(e.origin.kind)) return result;
    try {
      // The first prompt after /clear can beat the timer's ID check; bind first so it is not dropped.
      await reconnect($);
      now = await $.clock.now();
      apply({type:'new-prompt', id:sourceId(), text:result.text ?? e.text, at:now});
      redraw($);
    } catch {}
    return result;
  });
  // The matcher is what keeps sec-default from passing this hook over; PASSED_OVER_DOORS in inputs.js says which doors.
  on('session.append', {door: OBSERVED_DOORS}, async ($, e, next) => {
    const epoch = state.epoch;
    const result = await next(e);
    try {
      // Display-only record of rows Tom did not type; kept apart from summary sources.
      const entry = entryFromAppend(e, result);
      if (entry) {
        const stampSession = state.sessionId, stampEpoch = state.epoch;
        const at = await $.clock.now();
        // A row from a session that ended during the clock read must not reappear after the reset;
        // an unbound row (startup or the /clear gap) belongs to whichever session got bound meanwhile.
        const unbound = stampSession === UNKNOWN_SESSION || stampSession === BETWEEN_SESSIONS;
        if (state.sessionId === stampSession) { apply({type:'external-input', entry, sessionId:stampSession, epoch:stampEpoch, at}); redraw($); }
        else if (unbound) { apply({type:'external-input', entry, sessionId:state.sessionId, epoch:state.epoch, at}); redraw($); }
      }
    } catch { /* Classification failures must not change the stored row or the caller's result. */ }
    if (e.agentId || e.message.isMeta || !SUMMARY_DOORS.includes(e.door)) return result;
    try {
      const content = result.message?.content ?? e.message.content;
      const text = content.map(block => block.type === 'text' ? block.text : block.type === 'tool_result' ? typeof block.content === 'string' ? block.content : (block.content ?? []).filter(b => b.type === 'text').map(b => b.text).join('\n') : '').filter(Boolean).join('\n');
      apply({type:'source', epoch, source:{id:`e${epoch}-${e.uuid}`, role:e.door === 'tool-result' ? 'tool' : 'assistant', text, at:await $.clock.now()}});
      redraw($);
    } catch {}
    return result;
  });
  on('tool.call', async ($, e, next) => {
    if (e.agentId || next.origin.plugin !== 'engine') return next(e);
    const epoch = state.epoch;
    const id = e.tool_use_id ?? sourceId();
    try {
      now = await $.clock.now();
      const label = e.tool === 'Bash' ? `Bash：${boundedText(e.command ?? '',120)}` : e.tool;
      apply({type:'tool-start', id, epoch, agentId:null, tool:e.tool, label, at:now});
      apply({type:'source', epoch, source:{id:`e${epoch}-${id}-input`, role:'tool-input', text:safeText(e), at:now}});
      redraw($);
    } catch {}
    let result;
    try { result = await next(e); }
    catch (error) {
      apply({type:'tool-end', id, epoch, status:next.signal.aborted ? 'cancelled' : 'error', at:now});
      redraw($);
      throw error;
    }
    try {
      now = await $.clock.now();
      const status = next.signal.aborted || result.result?.interrupted === true ? 'cancelled' : result.deny ? 'denied' : result.isError || result.result?.isError === true ? 'error' : 'success';
      apply({type:'tool-end', id, epoch, status, at:now});
      apply({type:'source', epoch:state.epoch === epoch ? epoch : -1, source:{id:`e${epoch}-${id}-result`, role:`tool-${status}`, text:safeText({tool:e.tool,status,...result}), at:now}});
      redraw($);
    } catch {}
    return result;
  });
  on('tool.check', async ($, e, next) => {
    const result = await next(e);
    if (!e.agentId && result.decision === 'ask') { apply({type:'wait-unknown', at:now}); redraw($); }
    return result;
  });
  on('turn.start', async ($, e, next) => {
    const result = await next(e);
    if (!e.agentId) { apply({type:'turn-start', at:now}); redraw($); void readBranch($); }
    return result;
  });
  // A generator, the one form a streaming event loads in. Read-only: it forwards every chunk and records effort and usage.
  on('turn.step', async function* ($, e, next) {
    const startedIn = state.sessionId;
    const result = yield* next(e);
    // Subagent requests count too. A reply that lands after a reset belongs to the conversation that ended, unless it
    // started before the new one had an ID.
    try {
      const unbound = startedIn === UNKNOWN_SESSION || startedIn === BETWEEN_SESSIONS;
      if (unbound || state.sessionId === startedIn) session = {...session, tokens:addUsage(session.tokens, result.usage)};
    } catch { /* A count that cannot be added is skipped; the request and the rest of the observation go on. */ }
    // A model without effort leaves it out, which the page reads as 未知; a subagent's request is not the session's.
    if (!e.agentId) session = {...session, effort: e.effort ?? null};
    return result;
  });
  on('turn.complete', async ($, e, next) => {
    const result = await next(e);
    // A branch switched during the turn would otherwise stay on screen until the next prompt.
    if (!e.agentId) { apply({type:'turn-end', at:now}); redraw($); void readBranch($); }
    return result;
  });
  on('command.run', {command:'attention'}, async ($, e) => {
    closed = false;
    // "/attention 2" picks a page; any other argument only opens the panel on the page it already shows.
    const next = pageFromArgs(e.args);
    if (next !== null) setPage($, next);
    // Cleared whether or not the panel is known to be folded: an earlier load may have pinned a row this one never read about.
    statusPinned = false;
    try { $.ui.status(undefined); } catch {}
    if (parked) {
      parked = false;
      // Redraws the status line without the row.
      redraw($);
    }
    viewChanged($);
    await openPanel($);
    return {};
  });
  on('ui.focus', {requestId:'attention-mod'}, async ($, e, next) => {
    const moved = await next(e);
    if (!moved?.deny) focused = e.element ?? null;
    return moved;
  });
  // Not async: the key goes on by itself when the answer takes over 50 ms.
  on('ui.key', {component:'Pane', requestId:'attention-mod', key:'return'}, ($, e, next) => takeEnter($, e) ? {} : next(e));
  on('ui.close', {id:'attention-mod'}, ($, e, next) => { closed = true; focused = null; viewChanged($); return next(e); });
  // While parked, one coloured row goes under whatever the person's own status line printed.
  on('ui.render', {component:'StatusLine'}, ($, e, next) => {
    if (!parked) return next(e);
    let text = null;
    try {
      const kept = (e.props.text ?? '').replace(/\n+$/, '');
      const rows = kept ? kept.split('\n').length : 0;
      if (rows + 1 <= e.props.maxRows) {
        // The reset keeps a colour the person's script left open from bleeding into this row.
        const row = '\u001b[0m' + segmentsAnsi(statusSegments(statusFacts(), {hint:true}), themeFor('row'));
        text = kept ? `${kept}\n${row}` : row;
      }
    } catch { /* The person's status line is drawn unchanged. */ }
    if (text === null) return next(e);
    rowDrawnTick = ticks;
    // Cleared here rather than on the next tick, so the two forms are not on screen together in between.
    if (statusPinned) { clearPinned($); clearedInDrawAt = ticks; }
    return next({...e, props:{...e.props, text}});
  });
  on('ui.render', {component:'AskUserQuestion'}, ($, e, next) => {
    if (state.activities.some(a => a.id === e.requestId)) apply({type:'wait-start', id:e.requestId, kind:'question', at:now});
    return next(e);
  });
  on('ui.render', {component:'Pane', requestId:'attention-mod'}, ($, e) => {
    const els = $.ui.resolve(e);
    // Page two keeps the directory rows when a read fails, so what is missing reads as 未知 instead of vanishing.
    const worktree = worktreeView(worktreeRead, cwdNow) ?? {path:cwdNow ?? '未知', branch:'未知'};
    const view = paneRows(state, now, {worktree, agents:agentsView(agentsRead, now, endedAt), agentsExpanded, permissionExpanded, session});
    // Only the dock reliably has the height for bordered sections; any other placement keeps the compact layout.
    const dock = e.props.placement === 'dock';
    const theme = themeFor(e.props.placement);
    // The dock's height belongs to the host, so folding it would only leave a tall empty frame.
    const header = drawHeader(view, els, dock ? () => park($) : () => { collapsed = !collapsed; viewChanged($); if (collapsed) void refreshSession($); redraw($); }, e.props.placement);
    unfolded = dock || !collapsed;
    if (!unfolded) return els.Box({flexDirection:'column', children:[header, drawFoldedRow(els, theme)]});
    // The tab strip sits under the title in every expanded layout; each page then draws only its own sections.
    const head = [header, drawTabs(els, page, n => setPage($, n))];
    const pageView = {...view, sections: pageSections(view, page)};
    const body = dock ? drawDock($, pageView, els, theme, head, page !== 2) : page === 1 ? drawInline(pageView, els, theme, e.props.bodyColumns, head) : drawInlineSections($, pageView, els, theme, e.props.bodyColumns, head);
    // The feedback form sits at the foot of page two; the Theme page and Quick Notes fill pages three and four.
    const foot = page === 4 ? drawNotes($, els, theme, dock) : page === 3 ? drawThemes($, els, dock) : page === 2 ? drawFeedback($, els) : [];
    return els.Box({flexDirection:'column', children:[...body, ...foot]});
  });
}

/** The Theme page: each theme as it would look here, with a button on the ones not in use. */
function drawThemes($, {Box, Text, Button, Link}, dock) {
  const resolved = resolveBackground(settings.background, claudeTheme);
  const {heading, applyLabel, field, iconFont, themes} = previewModel(statusFacts(), settings, resolved, dock ? resolved.dock : resolved.background);
  return [
    Text({wrap:'wrap', children:heading}),
    ...(iconFont ? [Box({flexDirection:'row', flexWrap:'wrap', children:[Text({children:iconFont.note}), Link({href:iconFont.url, label:iconFont.label})]})] : []),
    ...themes.map(({name, active, runs, accent}) => Box({flexDirection:'column', marginTop:1, children:[
      Box({flexDirection:'row', children:[
        Text({bold:true, color:accent, children:`${name} `}),
        active ? Text({color:colorFor('success'), children:'● 使用中'}) : Button({key:`apply-${name}`, label:applyLabel, onPress:() => applyTheme($, field, name)}),
      ]}),
      runs.length ? Text({wrap:'truncate', children:drawRuns(Text, runs)}) : Text({dimColor:true, children:'讀取中…'}),
      ...(applyError?.name === name ? [Text({color:colorFor('danger'), wrap:'wrap', children:applyError.reason})] : []),
    ]})),
    Box({marginTop:1, children:[Text({dimColor:true, wrap:'wrap', children:'背景與分隔符號請到 /config 修改'})]}),
  ];
}

/** Quick Notes, titled in the theme's accent; the dock has the height for a frame in it too. The host colours the field itself. */
function drawNotes($, els, theme, dock) {
  const {Box, Text} = els;
  const accent = toneColor(theme, 'accent');
  const rows = [Text({bold:true, color:accent, children:'Quick Notes'}), ...drawNoteRows($, els, theme)];
  return dock ? [Box({flexDirection:'column', borderStyle:'round', borderColor:accent, paddingX:1, children:rows})] : rows;
}

const NOTE_FIELD = 'attention-notes';
// The element of the panel that has the keyboard, as far as the person's moves told. Null on a surface that reports none.
let focused = null;

/**
 * Enter in the note's field, taken before the field sees it: the field would empty itself, and the next key would then
 * replace the note. False when the key is not for the note.
 */
function takeEnter($, {shift, meta, ctrl}) {
  if (focused !== NOTE_FIELD || page !== 4 || notes.status !== 'ready' || shift || meta || ctrl) return false;
  // A backslash before Enter is the terminal's other way to type a new line.
  if (/\\$/m.test(notes.text)) return false;
  void inTurn($, () => settleNote($, true));
  redraw($);
  return true;
}

// The host asks nobody about keys it reads in one go, so an Enter can still get through and empty the field. It is then
// drawn empty for this long before it is drawn with the note: a drawing equal to the last one does not fill it, and with
// 2 ms the host skipped the empty one about one time in thirty.
const EMPTY_FIELD_MS = 60;
// From such an Enter until an input shows that the field holds the note again: `{key, shown, tail, isDrawnEmpty}`.
let emptied = null;

/** The input mounts only once the stored note is in hand, so a failed read can never be written over. */
function drawNoteRows($, els, theme) {
  const {Button, Text, Input} = els;
  const warning = children => Text({color:toneColor(theme, 'warning'), wrap:'wrap', children});
  if (notes.status === 'read-failed') return [
    warning('讀取失敗：筆記沒有載入，輸入框不會開啟。'),
    Button({key:'retry-notes', label:'重試', onPress:() => retryNotes($)}),
  ];
  if (notes.status !== 'ready') return [Text({dimColor:true, children:'讀取中…'})];
  const notice = notes.saveError === 'too-long' ? `未存：超過上限（${NOTE_LIMIT} 字），請縮短後再按 Enter。`
    : notes.saveError === 'failed' ? '未存：寫入失敗，5 秒後自動重試。' : null;
  // What this drawing shows. Its handlers may run after the note has moved on, and then act on what the person saw.
  const seen = notes;
  // Another text on screen by now fills the field by itself.
  if (emptied && (emptied.key !== notes.key || emptied.shown !== notes.shown)) emptied = null;
  // Reads `emptied` as it is when the input arrives: Enter and the keys behind it can all reach the same drawing.
  const typed = text => {
    const left = emptied?.key === seen.key && emptied.shown === seen.shown ? emptied : null;
    if (!left) { notes = editSeen(notes, seen, text, now); return; }
    const after = afterEnter({text:notes.shown === seen.shown ? notes.text : seen.text, tail:left.tail}, text);
    if (after.tail === null) emptied = null; else left.tail = after.tail;
    notes = editSeen(notes, seen, after.text, now);
  };
  return [
    // Enter saves at once; the timer saves a note left alone for a second.
    Input({key:NOTE_FIELD, label:'筆記', rows:3, value:emptied?.isDrawnEmpty ? '' : notes.text,
      onInput:text => {
        focused = NOTE_FIELD;
        // A field that is still empty cannot change to empty, so this one was full and has been cleared.
        if (!text && emptied?.tail === '') emptied = null;
        typed(text);
        redraw($);
      },
      onSubmit:text => {
        // Without a word that the field has the keyboard, nobody pressed Enter in it twice: an empty text is a cleared note.
        if (!text && focused !== NOTE_FIELD) emptied = null;
        typed(text);
        const left = emptied = {key:notes.key, shown:notes.shown, tail:'', isDrawnEmpty:true};
        $.clock.after(EMPTY_FIELD_MS, () => { left.isDrawnEmpty = false; redraw($); });
        redraw($);
        void inTurn($, () => settleNote($, true));
      }}),
    ...(notice ? [warning(notice)] : []),
    ...(notes.theirs ? drawConflict($, els, warning) : drawCopy($, els, theme)),
  ];
}

/** Both sides changed the note: this session's text stays in the field above, the other one is shown here. */
function drawConflict($, {Box, Text, Button}, warning) {
  const seen = notes, {theirs} = seen;
  const pick = choose => () => { notes = pickSeen(notes, seen, choose); void inTurn($, () => settleNote($, true)); redraw($); };
  return [
    warning('另一個 session 也改了這份筆記。上面是你的，下面是另一份；選一份之前，兩份都會留著。'),
    // Each line on its own, so stray control characters go but the line breaks stay.
    Text({wrap:'wrap', children:theirs.text === '' ? '（另一份已清空）' : theirs.text.split('\n').map(stripControls).join('\n')}),
    Box({flexDirection:'row', children:[
      Button({key:'note-keep-mine', label:'保留我的', onPress:pick(keepMine)}),
      Button({key:'note-keep-theirs', label:'採用另一份', onPress:pick(keepTheirs)}),
    ]}),
  ];
}

const COPY_RESULTS = {
  markdown: {tone:'success', text:'已複製 Markdown'},
  plain: {tone:'warning', text:'已複製原文：這次沒有拿到內容完整的排版。'},
  refused: {tone:'danger', text:'無法複製，請手動選取文字。'},
};

/**
 * The copy button and how the last press ended. There is nothing to copy in a blank note, nor before a conflict is
 * settled, and a note over the limit is not sent: the reply could not hold it.
 */
function drawCopy($, {Box, Text, Button}, theme) {
  if (!notes.text.trim() || notes.saveError === 'too-long') return [];
  if (noteCopy?.outcome === null) return [Text({dimColor:true, children:noteCopy.key === notes.key ? 'haiku 排版中…' : '另一個專案的筆記排版中…'})];
  const seen = notes;
  const result = noteCopy?.key === notes.key && noteCopy.text === notes.text ? COPY_RESULTS[noteCopy.outcome] : null;
  return [
    Box({flexDirection:'row', children:[
      Button({key:'note-export', label:'複製為 Markdown', onPress:press => { void copyNote($, seen, press.surface); }}),
      Text({dimColor:true, children:' 會送給 haiku 排版'}),
    ]}),
    ...(result ? [Text({color:toneColor(theme, result.tone), wrap:'wrap', children:result.text})] : []),
  ];
}

/**
 * Feedback form. Submitting only builds a Teams chat link with the typed text prefilled;
 * the person presses Enter in Teams, so the mod sends nothing and reads no session data.
 */
function drawFeedback($, {Box, Text, Button, Input, Link}) {
  const change = patch => { feedback = {...feedback, ...patch}; redraw($); };
  if (!feedback.open) return [Button({key:'open-feedback', label:'回饋', onPress:() => change({open:true, empty:false})})];
  const hasRecipient = recipient !== null;
  const copy = text => async press => {
    try { const r = await $.ui.copy({text, surface:press.surface}); change({copied:r.isCopied}); } catch { change({copied:false}); }
  };
  return [Box({flexDirection:'column', children:[
    Text({bold:true, children:'回饋'}),
    Text({dimColor:true, wrap:'wrap', children:'描述問題或改善建議，可用 bug: 或 idea: 開頭分類，Enter 產生 Teams 連結。'}),
    ...(hasRecipient ? [] : [
      Text({color:colorFor('warning'), wrap:'wrap', children:SETUP_HEADLINE[recipientNotice] ?? SETUP_HEADLINE.unset}),
      ...SETUP_STEPS.map(step => Text({wrap:'wrap', children:step})),
      Text({dimColor:true, wrap:'wrap', children:SETUP_COPY_HINT}),
    ]),
    Input({key:'attention-feedback', label:'內容', placeholder:'bug: ...', value:feedback.draft, submitLabel:hasRecipient ? '產生連結' : '產生內容',
      // Editing invalidates a link made from the older text, so redraw to drop it.
      onInput:value => change({draft:value, link:null, copied:null, empty:false}),
      onSubmit:value => {
        // A prefix with no text is empty feedback, so both paths agree on what counts as typed.
        const composed = composeMessage(value);
        const link = composed && hasRecipient ? buildTeamsLink(value, recipient) : null;
        // Without a recipient there is no link, but the same labelled text can still be copied.
        change({draft:value, link:link ?? (composed ? {message:composed.message, url:null, truncated:false} : null), copied:null, empty:!composed});
      }}),
    ...(feedback.empty ? [Text({color:colorFor('warning'), children:'請先輸入內容。'})] : []),
    ...(feedback.link ? [
      ...(feedback.link.url ? [
        Text({wrap:'wrap', children:'連結只含你輸入的文字，點開後在 Teams 確認內容，按 Enter 才會送出：'}),
        Link({href:feedback.link.url, label:'[ 在 Teams 開啟 ]'}),
        ...(feedback.link.truncated ? [Text({dimColor:true, wrap:'wrap', children:'內容過長，連結內已截斷；請改用「複製內容」貼上完整文字。'})] : []),
      ] : []),
      Button({key:'copy-feedback', label:'複製內容', onPress:copy(feedback.link.message)}),
      ...(feedback.copied === true ? [Text({dimColor:true, children:'已複製。'})] : feedback.copied === false ? [Text({dimColor:true, children:'無法複製，請手動選取文字。'})] : []),
    ] : []),
    Button({key:'close-feedback', label:'取消回饋', onPress:() => change(closedFeedback())}),
  ]})];
}

/** The status line's fields as coloured text, for a pane folded in place. No hint: the expand button is beside it. */
function drawFoldedRow({Text}, theme) {
  const segments = statusSegments(statusFacts(), {hint:false});
  if (!segments.length) return Text({dimColor:true, wrap:'truncate', children:'讀取中…'});
  return Text({wrap:'truncate', children:drawRuns(Text, styleRow(segments, theme))});
}

/** The folded row's styled runs as Text nodes. */
function drawRuns(Text, runs) {
  return runs.map(({text, color, background, bold, dim}) => Text({color, backgroundColor:background, bold, dimColor:dim, children:text}));
}

/** A dot then a coloured bold label, shared by both layouts so "● 動作：正在執行" reads the same. */
function labelled(Text, theme, row, tone) {
  return Text({wrap:'wrap', children:[
    ...(row.dot ? [Text({color:toneColor(theme, row.dot), children:'● '})] : []),
    Text({bold:true, color:toneColor(theme, tone), children:`${row.label}：`}),
    row.text,
  ]});
}

/** Title and version, then the toggle: native × closes the pane, this only folds it. */
function drawHeader(view, {Box, Text, Button}, toggle, placement) {
  return Box({flexDirection:'row', children:[
    Text({bold:true, wrap:'truncate', children:view.title}),
    // A plain space: Button prints its brackets flush against whatever precedes it.
    Text({children:' '}),
    Button({key:'toggle-collapse', label:collapsed && placement !== 'dock' ? '展開面板' : '收起面板', onPress:toggle}),
  ]});
}

/** Page tabs, in hotkey order. The digit hotkeys work while the panel has focus; the current page's label carries a dot. */
const PAGE_TABS = [[1, '即時'], [2, '更多'], [3, 'Theme'], [4, 'Notes']];
function drawTabs({Box, Button}, current, choose) {
  return Box({flexDirection:'row', children:PAGE_TABS.map(([n, name]) => Button({key:`page-${n}`, hotkey:String(n), label:n === current ? `● ${name}` : name, onPress:() => choose(n)}))});
}

/**
 * Bordered sections for the dock, which has the height for them. `titled` false drops each heading (page two):
 * its rows carry their own labels, and a title row left with nothing to show is not drawn.
 */
function drawDock($, view, {Box, Text, Button}, theme, head, titled = true) {
  // A lone dock pane gets no tab strip, so the frame shows no title; the body carries it instead.
  return [...head, ...view.sections.map(section => Box({flexDirection:'column', borderStyle:'round', borderColor:toneColor(theme, section.frame ?? section.tone), paddingX:1, children:[
    ...(titled || section.meta ? [Box({flexDirection:'row', justifyContent:'space-between', children:[
      // No brackets: the host's Button draws "[ label ]", so only things you can press may wear them.
      ...(titled ? [Text({bold:true, color:toneColor(theme, section.tone), wrap:'truncate', children:section.label})] : []),
      ...(section.meta ? [Text({dimColor:true, wrap:'truncate', children:section.meta})] : []),
      ...(titled && section.toggle ? [toggleButton($, Button, section.toggle)] : []),
    ]})] : []),
    ...(section.id === 'inputs'
      ? (section.empty ? [Text({dimColor:true, wrap:'truncate', children:section.empty})] : inputRowNodes(section.rows, {Box, Text}, 0))
      : section.rows.map(row => labelled(Text, theme, row, section.tone))),
    ...section.notes.map(note => Text({wrap:'wrap', color:toneColor(theme, note.tone), dimColor:note.tone === 'muted', children:note.text})),
    // With no title row, the button follows what it expands.
    ...(!titled && section.toggle ? [toggleButton($, Button, section.toggle)] : []),
  ]}))];
}

/** The button a section carries to show or hide its extra lines. */
function toggleButton($, Button, {id, expanded, open, close}) {
  return Button({key:`toggle-${id}`, label:expanded ? close : open, onPress:() => {
    if (id === 'agents') agentsExpanded = !agentsExpanded;
    else permissionExpanded = !permissionExpanded;
    redraw($);
  }});
}

/** The 0.2.0 flat rows with colour added; used wherever height is scarce. */
function drawInline(view, els, theme, bodyColumns, head) {
  const {Text} = els;
  const inputs = sectionById(view, 'inputs');
  return [
    ...head,
    // Box borders draw all four sides, so the rule is a line of box-drawing cells sized to the body.
    Text({dimColor:true, wrap:'truncate', children:'─'.repeat(Math.max(1, bodyColumns))}),
    ...inlineFields(view).map(field => labelled(Text, theme, field, field.tone)),
    Text({wrap:'truncate', children:[Text({bold:true, color:toneColor(theme, inputs.tone), children:`${inputs.label}：`}), inputs.empty ?? '']}),
    ...inputRowNodes(inputs.rows, els, 2),
    ...inputs.notes.map(note => Text({wrap:'wrap', color:toneColor(theme, note.tone), dimColor:note.tone === 'muted', children:note.text})),
    Text({wrap:'wrap', children:''}),
    ...footerNotes(view).map(note => Text({wrap:'wrap', color:toneColor(theme, note.tone), dimColor:note.tone === 'muted', children:note.text})),
  ];
}

/** Pages two to four in the flat layout: each section's rows in order, with no heading; each row's own label says what it is. */
function drawInlineSections($, view, els, theme, bodyColumns, head) {
  const {Text} = els;
  return [
    ...head,
    Text({dimColor:true, wrap:'truncate', children:'─'.repeat(Math.max(1, bodyColumns))}),
    ...view.sections.flatMap(section => [
      ...section.rows.map(row => labelled(Text, theme, row, section.tone)),
      ...section.notes.map(note => Text({wrap:'wrap', color:toneColor(theme, note.tone), dimColor:note.tone === 'muted', children:note.text})),
      ...(section.toggle ? [toggleButton($, els.Button, section.toggle)] : []),
    ]),
  ];
}

/** Serialize an excerpt, never retain full tool arguments or outputs. */
function safeText(value) {
  try { return boundedText(JSON.stringify(value)); } catch { return '[unavailable source]'; }
}

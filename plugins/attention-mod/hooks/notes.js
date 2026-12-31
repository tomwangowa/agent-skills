/**
 * Quick Notes as pure transitions: no `$` here, so the rules are tested without the host. Several sessions share one
 * note, so every write names the version it replaces, and a text is only ever replaced by someone who has seen it.
 *
 * An entry is {text, version}: what the store holds under a key. The version is opaque: it is compared, never ordered.
 */
export const NOTE_LIMIT = 32768;
/** Saves wait this long after the last edit, so a burst of typing is one write. */
export const IDLE_MS = 1000;
/** A failed write waits this long before the next try, so a broken store is not hammered every second. */
export const RETRY_MS = 5000;

const UNSET = {text: '', version: 0};

/**
 * - `base`: the entry the text on screen started from. Text that differs from it is not in the store yet.
 * - `theirs`: set only while both sides changed the note; the entry the other session saved. `text` is then this session's.
 * - `draft`: where the store keeps `text` until the person picks one of the two.
 * - `waiting`: drafts of other sessions that ended before anyone picked, shown one after another.
 * - `borrowed`: the text on screen is such a draft and nobody has typed in it here, so it is not this session's to keep.
 * - `shown`: a new object each time something other than typing replaces the text on screen; see editSeen.
 */
export function createNotes() {
  return {status: 'idle', key: null, text: '', base: UNSET, theirs: null, draft: null, waiting: [], borrowed: false, shown: {}, lastEditAt: 0, saveError: null, retryAt: 0};
}

/** The store key: one note per git common dir, so every worktree of a repository shares it. */
export function keyFor(read) {
  if (!read) return null;
  return read.commonDir ? `notes:${read.commonDir}` : `notes-cwd:${read.cwd}`;
}

const DRAFTS = 'notes-draft:';

/** Each unsettled text gets a key of its own: in a shared one, a third session would write over the second's. */
export function draftKey(key, id) {
  return `${DRAFTS}${key}#${id}`;
}

/** Whether a store key is a draft of this note. A path may hold a '#', the id never does, so the last one divides them. */
export function isDraftOf(storeKey, key) {
  return storeKey.slice(0, storeKey.lastIndexOf('#')) === `${DRAFTS}${key}`;
}

/**
 * A versioned read as an entry. Null when it cannot be trusted, so that nothing is written over it: the value is not
 * text, or there is no version, as from a Claude Code that does not know versioned reads and answers the bare value.
 */
export function entryOf(read) {
  const {value, version} = read ?? {};
  if (typeof version !== 'number') return null;
  if (value === undefined) return {text: '', version};
  return typeof value === 'string' ? {text: value, version} : null;
}

export function beginRead(key) {
  return {...createNotes(), status: 'reading', key};
}

export function loaded(notes, entry, drafts = []) {
  if (!entry) return loadFailed(notes);
  return {...notes, status: 'ready', text: entry.text, base: entry, waiting: drafts};
}

export function loadFailed(notes) {
  return {...notes, status: 'read-failed'};
}

const isTooLong = text => [...text].length > NOTE_LIMIT;

export function edit(notes, text, now) {
  // The flag is set here, not only at save time, so the panel can say why the note is not kept.
  return {...notes, text, borrowed: false, lastEditAt: now, saveError: isTooLong(text) ? 'too-long' : null, retryAt: 0};
}

/**
 * Typing that arrives from a drawing of the note, `seen`. When another text has replaced that one since, the person
 * typed without seeing it, so the edit goes back on top of what they saw: the replaced text is then the other side of a
 * conflict instead of being written over.
 */
export function editSeen(notes, seen, text, now) {
  // Another project's note is on screen by now, and this text is not for it.
  if (notes.key !== seen.key) return notes;
  if (notes.shown === seen.shown) return edit(notes, text, now);
  if (text === seen.text) return notes;
  // A draft raised meanwhile goes back to the ones that wait.
  const waiting = notes.draft && notes.draft.key !== seen.draft?.key ? [notes.draft, ...notes.waiting] : notes.waiting;
  return edit({...seen, waiting}, text, now);
}

/**
 * What the note is after an input that may come from a field Enter has emptied. The terminal clears it without a word, so
 * the field holds either all of `text`, or only `tail`: what was typed since, which `text` already ends with. Returns the
 * new {text, tail}, the tail null once the field is known to hold everything. When both fit, the smaller change wins: a
 * wrong guess then doubles a piece of the note instead of dropping the rest of it.
 */
export function afterEnter({text, tail}, value) {
  const isWhole = isOneEdit(text, value) && (value.length >= text.length || value.length - tail.length > text.length - value.length);
  return isWhole ? {text: value, tail: null} : {text: text.slice(0, text.length - tail.length) + value, tail: value};
}

/** Whether `value` is `text` with one piece added or one piece taken out. */
function isOneEdit(text, value) {
  const most = Math.min(text.length, value.length);
  let start = 0, end = 0;
  while (start < most && text[start] === value[start]) start += 1;
  while (end < most - start && text.at(-1 - end) === value.at(-1 - end)) end += 1;
  return start + end === most;
}

/** Takes in what the store holds now, whether a poll found it or a write that missed. */
export function observed(notes, entry) {
  // Both sides hold the same text, so there is nothing to pick.
  if (entry.text === notes.text) return {...notes, base: entry, theirs: null, saveError: null};
  if (!notes.theirs) {
    if (notes.text === notes.base.text) return {...notes, text: entry.text, base: entry, shown: {}};
    // Only the version moved: the text this session edited is still the one in the store.
    if (entry.text === notes.base.text) return {...notes, base: entry};
  }
  return {...notes, theirs: entry};
}

/** A choice made on a drawing of the conflict, `seen`. Once either text has changed, the person has not seen what they would decide about. */
export function pickSeen(notes, seen, choose) {
  return notes.key === seen.key && notes.shown === seen.shown && notes.theirs?.text === seen.theirs?.text ? choose(notes) : notes;
}

/** This session's text now builds on the other one, so the next save replaces exactly the text the person was shown. */
export function keepMine(notes) {
  // Whoever typed it, the person wants it kept from here on.
  return notes.theirs ? {...notes, base: notes.theirs, theirs: null, borrowed: false, retryAt: 0} : notes;
}

export function keepTheirs(notes) {
  return notes.theirs ? {...notes, text: notes.theirs.text, base: notes.theirs, theirs: null, shown: {}, saveError: null, retryAt: 0} : notes;
}

/** Shows the next draft left by a session that ended before anyone picked. */
export function raiseWaiting(notes) {
  const [draft, ...waiting] = notes.waiting;
  return {...notes, text: draft.text, theirs: draft.text === notes.base.text ? null : notes.base, draft, waiting, borrowed: true, shown: {}, saveError: isTooLong(draft.text) ? 'too-long' : null};
}

/** Whether the store holds everything on screen, so the note may leave it. */
export function isKept(notes) {
  if (notes.status !== 'ready') return true;
  return notes.theirs ? notes.draft?.text === notes.text : notes.text === notes.base.text;
}

/**
 * What to do next about the note: 'save' or 'draft' writes the text, 'refuse' says it is too long, 'drop' removes a
 * settled draft, 'raise' shows a waiting one. `force` (Enter, a page switch) skips the idle and retry waits.
 */
export function nextStep(notes, now, force) {
  if (notes.status !== 'ready') return 'none';
  const resting = !force && now < notes.retryAt;
  if (!isKept(notes)) {
    if (!force && now - notes.lastEditAt < IDLE_MS) return 'none';
    // The limit is the note's. A side of a conflict is kept whatever its length, because nothing else holds it.
    if (!notes.theirs && isTooLong(notes.text)) return 'refuse';
    if (resting) return 'none';
    return notes.theirs ? 'draft' : 'save';
  }
  if (notes.theirs || resting) return 'none';
  // Only now that the note itself holds what the person picked.
  if (notes.draft) return 'drop';
  // Left to the timer: raised right after a choice, the next text would be under the second half of a double press.
  return notes.waiting.length && !force ? 'raise' : 'none';
}

/** Text typed while the write was in flight stays unsaved, and a too-long notice about that text stays too. */
export function saved(notes, entry) {
  return {...notes, base: entry, ...settledError(notes)};
}

export function draftSaved(notes, draft) {
  return {...notes, draft, ...settledError(notes)};
}

const settledError = notes => ({saveError: notes.saveError === 'too-long' ? 'too-long' : null, retryAt: 0});

export function writeFailed(notes, now) {
  // An over-limit note keeps its notice: the text is still too long whatever the write did.
  return {...notes, saveError: notes.saveError === 'too-long' ? 'too-long' : 'failed', retryAt: now + RETRY_MS};
}

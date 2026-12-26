/** The part of the view that outlives a reload: whether the panel is folded or closed, and which page it shows. Pure functions only. */

export const INITIAL_UI = {parked:false, closed:false, collapsed:false, page:1};
const PAGES = [1, 2, 3, 4];

/** A stored view with each field checked on its own, because an older version may have written it. */
export function uiFrom(raw) {
  const flag = key => raw?.[key] === true;
  return {parked:flag('parked'), closed:flag('closed'), collapsed:flag('collapsed'), page:PAGES.includes(raw?.page) ? raw.page : INITIAL_UI.page};
}

/**
 * The view a startup read turns into. `read` is what came back, `late` whether the startup wait was already over, and
 * `rebound` whether another session was bound meanwhile. Where nobody can tell if the person had closed the panel, it
 * counts as closed: a panel that stays away can be opened by hand, one that opens by itself breaks their choice.
 */
export function startupView(read, {late, rebound}) {
  if (read.kind === 'stored') return uiFrom(read.value);
  const unsure = rebound || (read.kind === 'failed' && late);
  return {...INITIAL_UI, closed:unsure};
}

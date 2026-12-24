/** The part of the view that outlives a reload: whether the panel is folded or closed, and which page it shows. Pure functions only. */

export const INITIAL_UI = {parked:false, closed:false, collapsed:false, page:1};
const PAGES = [1, 2, 3, 4];

/** A stored view with each field checked on its own, because an older version may have written it. */
export function uiFrom(raw) {
  const flag = key => raw?.[key] === true;
  return {parked:flag('parked'), closed:flag('closed'), collapsed:flag('collapsed'), page:PAGES.includes(raw?.page) ? raw.page : INITIAL_UI.page};
}

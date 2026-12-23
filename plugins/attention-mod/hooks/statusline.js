/**
 * The one-line row drawn while the panel is folded. The same fields feed the status line, the narrow folded pane and
 * the plain-text fallback, so the three cannot drift apart. Pure functions only.
 */
import {colorFor} from './theme.js';

/** Names and waiting text come from outside; an escape or a line break in one would corrupt the status line. */
export function stripControls(text) {
  return String(text).replace(/[\u0000-\u001f\u007f-\u009f]/g, '');
}

/** Same thresholds as a typical context meter: comfortable, getting full, nearly full. */
export function contextTone(percent) {
  if (percent >= 80) return 'danger';
  return percent >= 60 ? 'warning' : 'success';
}

const clean = value => value == null ? '' : stripControls(value);

/** Only a Windows path is split on backslashes: in a POSIX path a backslash is part of the name. */
const folderName = cwd => cwd.split(/^(?:[A-Za-z]:|\\\\)/.test(cwd) ? /[\\/]/ : '/').filter(Boolean).pop() ?? '/';

/**
 * Fields in drawing order; one with no value is left out. The waiting field comes first and the hint last, so a narrow
 * terminal cuts the hint before the thing the person has to act on.
 */
export function statusSegments({waiting, model, effort, branch, cwd, percent}, {hint}) {
  const segments = [];
  const add = (key, text, tone, extra = {}) => { if (text) segments.push({key, text, tone, ...extra}); };
  if (clean(waiting)) add('waiting', `需要你：${clean(waiting)}`, 'warning', {bold:true});
  add('model', clean(model), 'model', clean(effort) ? {note:clean(effort)} : {});
  add('branch', clean(branch), 'branch');
  if (clean(cwd)) add('dir', folderName(clean(cwd)), null, {bold:true});
  if (Number.isFinite(percent)) add('context', `ctx ${Math.round(percent)}%`, contextTone(percent));
  if (hint) add('hint', '/attention 打開面板', null, {dim:true});
  return segments;
}

const noted = segment => segment.note ? ` (${segment.note})` : '';

export function segmentsText(segments) {
  return segments.map(segment => segment.text + noted(segment)).join(' | ');
}

const SGR = {red:31, green:32, yellow:33, magenta:35, cyan:36};
const RESET = '\u001b[0m';

/** Wraps text in its escape codes; with none to apply it stays plain. */
function paint(text, codes) {
  return codes.length ? `\u001b[${codes.join(';')}m${text}${RESET}` : text;
}

export function segmentsAnsi(segments) {
  return segments.map(segment => {
    const color = SGR[colorFor(segment.tone)];
    const codes = [...(color ? [color] : []), ...(segment.bold ? [1] : []), ...(segment.dim ? [2] : [])];
    return paint(segment.text, codes) + (segment.note ? paint(noted(segment), [2]) : '');
  }).join(paint(' | ', [2]));
}

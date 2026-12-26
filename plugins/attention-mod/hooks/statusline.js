/**
 * The one-line row drawn while the panel is folded. The same fields feed the status line, the narrow folded pane and
 * the plain-text fallback, so the three cannot drift apart. Pure functions only.
 */
import {DEFAULT_THEME, toneColor} from './theme.js';
import {formatCost, percentLeft, quotaTone} from './usage.js';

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

// A gateway's spend_limit is left out: it is not a subscription window, so the cost says more there.
const QUOTAS = [{kind:'five_hour', key:'quota5h', label:'5h'}, {kind:'seven_day', key:'quota7d', label:'7d'}];

/**
 * Fields in drawing order; one with no value is left out. The waiting field comes first and the hint last, so a narrow
 * terminal cuts the hint before the thing the person has to act on.
 */
export function statusSegments({waiting, model, effort, branch, cwd, percent, rateLimits, cost}, {hint}) {
  const segments = [];
  const add = (key, text, tone, extra = {}) => { if (text) segments.push({key, text, tone, ...extra}); };
  if (clean(waiting)) add('waiting', `需要你：${clean(waiting)}`, 'warning', {bold:true});
  add('model', clean(model), 'model', clean(effort) ? {note:clean(effort)} : {});
  if (clean(cwd)) add('dir', folderName(clean(cwd)), null, {bold:true});
  add('branch', clean(branch), 'branch');
  if (Number.isFinite(percent)) add('context', `ctx ${Math.round(percent)}%`, contextTone(percent));
  const windows = QUOTAS.map(quota => ({...quota, limit:rateLimits?.find(limit => limit.kind === quota.kind)})).filter(({limit}) => limit);
  for (const {key, label, limit} of windows) {
    const left = percentLeft(limit.percentUsed);
    if (left !== null) add(key, `${label} left ${left}%`, quotaTone(left));
  }
  // Inside a subscription the dollar figure is no charge at all, so it only stands in where there is no quota.
  if (!windows.length) add('cost', formatCost(cost), null);
  if (hint) add('hint', '/attention 打開面板', null, {dim:true});
  return segments;
}

// Nerd Font glyphs, written as escapes because an editor without the font shows them all as the same box.
const FIELD_ICONS = {
  model: '\uf2db', // microchip; only seen behind the waiting field
  dir: '\uf07b', // folder
  branch: '\uf418', // git branch
  context: '\uf0e4', // gauge
  quota5h: '\uf017', // clock
  quota7d: '\uf073', // calendar
  cost: '\uf155', // dollar sign
};

/**
 * What is drawn in front of a field that follows another one. An icon takes one cell but most Nerd Fonts draw it nearly
 * two cells wide, so it gets a second space behind it to spill into.
 */
function separatorBefore(segment, theme) {
  const icon = theme.icons && FIELD_ICONS[segment.key];
  return icon ? ` ${icon}  ` : ` ${theme.separator} `;
}

const noted = segment => segment.note ? ` (${segment.note})` : '';

export function segmentsText(segments, theme = DEFAULT_THEME) {
  return segments.map((segment, index) => (index ? separatorBefore(segment, theme) : '') + segment.text + noted(segment)).join('');
}

/** Fields as coloured text with a dim separator between them. */
function plainRuns(segments, theme) {
  return segments.flatMap((segment, index) => [
    ...(index ? [{text:separatorBefore(segment, theme), dim:true}] : []),
    {text:segment.text, color:toneColor(theme, segment.tone), ...(segment.bold && {bold:true}), ...(segment.dim && {dim:true})},
    ...(segment.note ? [{text:noted(segment), dim:true}] : []),
  ]);
}

/**
 * Fields as filled blocks. The hint gets no block: it is the least important field and the first a narrow terminal cuts.
 * The first block has no space on its left, so its text lines up with the person's own status line above it.
 */
function blockRuns(segments, theme) {
  const {blocks} = theme;
  return segments.flatMap((segment, index) => {
    const block = blocks.fields[segment.key];
    if (!block) return [{text:`${index ? ' ' : ''}${segment.text}`, dim:true}];
    const {background} = block;
    const lead = index ? ' ' : '';
    const text = {color: block.toned ? blocks.tones[segment.tone] : block.color, background, ...(segment.bold && {bold:true})};
    return [
      ...(index ? [{text:separatorBefore(segment, theme), ...blocks.separator}] : []),
      ...(segment.note
        ? [{text:lead + segment.text, ...text}, {text:`${noted(segment)} `, color:blocks.note, background}]
        : [{text:`${lead}${segment.text} `, ...text}]),
    ];
  });
}

/** The row as styled runs of text. The status line and the panel both draw from these. */
export function styleRow(segments, theme = DEFAULT_THEME) {
  return theme.blocks ? blockRuns(segments, theme) : plainRuns(segments, theme);
}

const SGR = {red:31, green:32, yellow:33, magenta:35, cyan:36};
const RESET = '\u001b[0m';

/** SGR parameters for a named colour, or a 24-bit one written as hex; Claude Code reduces those where the terminal has fewer. */
function colorCodes(color, extended) {
  if (!color) return [];
  if (!color.startsWith('#')) return [SGR[color]];
  return [extended, 2, ...[1, 3, 5].map(at => parseInt(color.slice(at, at + 2), 16))];
}

/** Wraps a run in its escape codes; with none to apply it stays plain. */
function paint({text, color, background, bold, dim}) {
  const codes = [...colorCodes(color, 38), ...colorCodes(background, 48), ...(bold ? [1] : []), ...(dim ? [2] : [])];
  return codes.length ? `\u001b[${codes.join(';')}m${text}${RESET}` : text;
}

export function segmentsAnsi(segments, theme = DEFAULT_THEME) {
  return styleRow(segments, theme).map(paint).join('');
}

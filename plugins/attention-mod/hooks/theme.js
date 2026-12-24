/** Colours and separators the panel and the folded row draw with. Pure data and functions; settings are read in register.js. */
// The default theme uses named terminal colours, so the pane follows the user's terminal instead of fixed hex values.
// muted is left out on purpose: gray vanished on the dock's gray background in the 2026-10-05 PoC, so it uses the terminal default.
// accent is cyan, not blue: the summary's blue was hard to read on a dark background.
// model and branch are the folded row's own fields, coloured so neighbouring fields never share one.
const COLORS = {accent:'cyan', success:'green', warning:'yellow', danger:'red', input:'magenta', model:'cyan', branch:'magenta'};

/** Colour for a semantic tone; unknown tones return undefined, which draws in the terminal default. */
export function colorFor(tone) {
  return Object.hasOwn(COLORS, tone) ? COLORS[tone] : undefined;
}

const DEFAULT_NAME = '預設';
const FOLLOW_THEME = '跟著 theme';

/** The folded row's blocks. Colours belong to the field, not to its position, so a missing field moves no colour. */
function warmBlocks(paper) {
  const onPaper = {color:'#000000', background:paper};
  const onBlack = {color:'#ffffff', background:'#000000'};
  // Takes its text colour from `tones`.
  const toned = {background:'#000000', toned:true};
  return {
    separator: {color:'#000000', background:'#ff8c00', bold:true},
    note: '#595959',
    // Fixed shades: a named colour could be unreadable on a fixed black block.
    tones: {success:'#5fd75f', warning:'#ffd400', danger:'#ff6b6b'},
    fields: {
      waiting: {color:'#000000', background:'#ffd400'},
      model: onPaper, branch: onPaper,
      dir: onBlack,
      cost: onPaper,
      context: toned, quota5h: toned, quota7d: toned,
    },
  };
}

// The names are also the values /config stores: renaming one would silently put its users back on the default.
// Status tones (success, warning, danger) are never overridden, so yellow means "waiting for you" in every theme.
const THEMES = {
  [DEFAULT_NAME]: {separator:'|', dark:{colors:{}, blocks:null}, light:{colors:{}, blocks:null}},
  '暖流': {
    separator:'‹‹‹',
    dark: {colors:{accent:'#ff8c00', input:'#ffffff'}, blocks:warmBlocks('#ffffff')},
    // White blocks and bright orange text both vanish on a light background.
    light: {colors:{accent:'#b24a00', input:'#000000'}, blocks:warmBlocks('#ffe0b0')},
  },
};
export const THEME_NAMES = Object.keys(THEMES);

// Mirrors userConfig in .claude-plugin/plugin.json; the first value of each is its default.
const SETTINGS = {
  darkTheme: THEME_NAMES,
  lightTheme: THEME_NAMES,
  background: ['自動', '深色', '淺色'],
  separator: [FOLLOW_THEME, '‹‹‹', '<<', '/', '|', '~~'],
};

/** The four appearance settings, with a missing or unknown value replaced by its default. */
export function settingsFrom(options) {
  return Object.fromEntries(Object.entries(SETTINGS).map(([key, values]) => [key, values.includes(options?.[key]) ? options[key] : values[0]]));
}

const kindOf = claudeTheme => /^(dark|light)/.exec(claudeTheme ?? '')?.[1] ?? null;

/**
 * Whether to draw for a dark or a light background. The dock is separate: Claude Code paints it in its own theme's
 * colour, while the folded row and the inline pane sit on the terminal's background.
 */
export function resolveBackground(setting, claudeTheme) {
  const kind = kindOf(claudeTheme);
  const chosen = {'深色':'dark', '淺色':'light'}[setting] ?? null;
  const background = chosen ?? kind ?? 'dark';
  const reason = chosen ? '依設定' : kind ? `依 Claude Code 主題 ${claudeTheme}` : '無法判斷，當成深色';
  return {background, dock: kind ?? background, reason};
}

/** One theme in its dark or light variant, with the separator to draw between the folded row's fields. */
export function buildTheme(name, variant, separatorSetting) {
  const theme = THEMES[name];
  return {name, separator: separatorSetting === FOLLOW_THEME ? theme.separator : separatorSetting, ...theme[variant]};
}

/** The background picks which theme is on; `variant` picks its shades, which differ from it only in the dock. */
export function activeTheme(settings, background, variant = background) {
  return buildTheme(background === 'light' ? settings.lightTheme : settings.darkTheme, variant, settings.separator);
}

export const DEFAULT_THEME = buildTheme(DEFAULT_NAME, 'dark', FOLLOW_THEME);

/** Colour for a semantic tone in a theme. */
export function toneColor(theme, tone) {
  return Object.hasOwn(theme.colors, tone) ? theme.colors[tone] : colorFor(tone);
}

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
const ICONS = '圖示';

// The mod cannot see which font the terminal uses, so icons are only drawn when chosen, and the note says what to do when they fail to show.
export const ICON_FONT = {
  note: '圖示若變成方框或問號，請安裝 Nerd Font 字型：',
  label: 'nerdfonts.com/font-downloads',
  url: 'https://www.nerdfonts.com/font-downloads',
};

/**
 * One background's half of a block theme. `paper` blocks (model, branch, cost) and `ink` blocks (directory, context,
 * quota) take turns, with the separator between them. Colours belong to the field, not to its position, so a missing
 * field moves no colour.
 */
function blockVariant({ink, onInk, success, warning, danger}, {separator, onSeparator, paper, onPaper, note, accent, input}) {
  const onPaperBlock = {color:onPaper, background:paper};
  // Takes its text colour from `tones`.
  const toned = {background:ink, toned:true};
  return {
    colors: {accent, input},
    blocks: {
      separator: {color:onSeparator, background:separator, bold:true},
      note,
      // Fixed shades: a named colour could be unreadable on a fixed block.
      tones: {success, warning, danger},
      fields: {
        waiting: {color:ink, background:warning},
        model: onPaperBlock, branch: onPaperBlock,
        dir: {color:onInk, background:ink},
        cost: onPaperBlock,
        context: toned, quota5h: toned, quota7d: toned,
      },
    },
  };
}

/** The ink blocks are the same dark shade on both backgrounds: yellow and green text is hard to read on a pale block. */
const blockTheme = (inks, dark, light) => ({separator:'‹‹‹', dark:blockVariant(inks, dark), light:blockVariant(inks, light)});

// The names are also the values /config stores: renaming one would silently put its users back on the default.
// Status tones (success, warning, danger) keep their meaning, so yellow means "waiting for you" in every theme.
// The five after 暖流 take their colours from the published palettes credited in README.md, except where noted.
const THEMES = {
  [DEFAULT_NAME]: {separator:'|', dark:{colors:{}, blocks:null}, light:{colors:{}, blocks:null}},
  '暖流': blockTheme(
    {ink:'#000000', onInk:'#ffffff', success:'#5fd75f', warning:'#ffd400', danger:'#ff6b6b'},
    {separator:'#ff8c00', onSeparator:'#000000', paper:'#ffffff', onPaper:'#000000', note:'#595959', accent:'#ff8c00', input:'#ffffff'},
    // White blocks and bright orange text both vanish on a light background.
    {separator:'#ff8c00', onSeparator:'#000000', paper:'#ffe0b0', onPaper:'#000000', note:'#595959', accent:'#b24a00', input:'#000000'},
  ),
  Catppuccin: blockTheme(
    {ink:'#1e1e2e', onInk:'#cdd6f4', success:'#a6e3a1', warning:'#f9e2af', danger:'#f38ba8'},
    {separator:'#cba6f7', onSeparator:'#11111b', paper:'#45475a', onPaper:'#cdd6f4', note:'#bac2de', accent:'#cba6f7', input:'#89dceb'},
    {separator:'#8839ef', onSeparator:'#eff1f5', paper:'#ccd0da', onPaper:'#4c4f69', note:'#4c4f69', accent:'#8839ef', input:'#4c4f69'},
  ),
  Dracula: blockTheme(
    {ink:'#282a36', onInk:'#f8f8f2', success:'#50fa7b', warning:'#f1fa8c', danger:'#ff5555'},
    {separator:'#ff79c6', onSeparator:'#21222c', paper:'#44475a', onPaper:'#f8f8f2', note:'#cfcfde', accent:'#ff79c6', input:'#8be9fd'},
    {separator:'#a3144d', onSeparator:'#fffbeb', paper:'#cfcfde', onPaper:'#1f1f1f', note:'#44475a', accent:'#a3144d', input:'#036a96'},
  ),
  'Tokyo Night': blockTheme(
    {ink:'#1a1b26', onInk:'#c0caf5', success:'#9ece6a', warning:'#e0af68', danger:'#f7768e'},
    {separator:'#7aa2f7', onSeparator:'#16161e', paper:'#3b4261', onPaper:'#c0caf5', note:'#a9b1d6', accent:'#7aa2f7', input:'#bb9af7'},
    {separator:'#3760bf', onSeparator:'#e1e2e7', paper:'#c4c8da', onPaper:'#1a1b26', note:'#3b4261', accent:'#3760bf', input:'#7847bd'},
  ),
  Everforest: blockTheme(
    {ink:'#2d353b', onInk:'#d3c6aa', success:'#a7c080', warning:'#dbbc7f', danger:'#e67e80'},
    {separator:'#a7c080', onSeparator:'#232a2e', paper:'#475258', onPaper:'#d3c6aa', note:'#d3c6aa', accent:'#a7c080', input:'#7fbbb3'},
    // accent and input are darker than the published green and blue, which are too pale to read on white.
    {separator:'#93b259', onSeparator:'#232a2e', paper:'#e6e2cc', onPaper:'#2d353b', note:'#475258', accent:'#5b6b1c', input:'#2a6f94'},
  ),
  // The palette has no plain green, so success is its grey-green "leaf".
  'Rosé Pine': blockTheme(
    {ink:'#191724', onInk:'#e0def4', success:'#95b1ac', warning:'#f6c177', danger:'#eb6f92'},
    {separator:'#ebbcba', onSeparator:'#191724', paper:'#403d52', onPaper:'#e0def4', note:'#e0def4', accent:'#ebbcba', input:'#c4a7e7'},
    {separator:'#d7827e', onSeparator:'#191724', paper:'#dfdad9', onPaper:'#464261', note:'#464261', accent:'#286983', input:'#464261'},
  ),
};
export const THEME_NAMES = Object.keys(THEMES);

// Mirrors userConfig in .claude-plugin/plugin.json; the first value of each is its default.
const SETTINGS = {
  darkTheme: THEME_NAMES,
  lightTheme: THEME_NAMES,
  background: ['自動', '深色', '淺色'],
  separator: [FOLLOW_THEME, '‹‹‹', '<<', '/', '|', '~~', ICONS],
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

/**
 * One theme in its dark or light variant, with the separator to draw between the folded row's fields. With `icons` on,
 * the theme's own separator remains for a field that has no icon.
 */
export function buildTheme(name, variant, separatorSetting) {
  const theme = THEMES[name];
  const icons = separatorSetting === ICONS;
  return {name, icons, separator: icons || separatorSetting === FOLLOW_THEME ? theme.separator : separatorSetting, ...theme[variant]};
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

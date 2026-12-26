/** What the Theme page shows: each theme drawn for the background in use. Pure functions only. */
import {ICON_FONT, THEME_NAMES, buildTheme, toneColor} from './theme.js';
import {statusSegments, styleRow} from './statusline.js';

const KINDS = {dark:{label:'深色', field:'darkTheme'}, light:{label:'淺色', field:'lightTheme'}};

/**
 * One entry per theme, its name in the theme's panel accent. The sample row leaves the model out, so it fits the dock's
 * 48 columns. `variant` is the shade the panel around the preview uses, which in the dock can differ from the
 * terminal's background.
 */
export function previewModel({cwd, branch, percent}, settings, {background, reason}, variant = background) {
  const {label, field} = KINDS[background];
  const segments = statusSegments({cwd, branch, percent}, {hint:false});
  return {
    // First on the page: applying a theme reloads the mod, and the page then starts at its top again.
    heading:`${label}使用中：${settings[field]}（${reason}）`, applyLabel:`套用到${label}`, field,
    iconFont: buildTheme(settings[field], background, settings.separator).icons ? ICON_FONT : null,
    themes: THEME_NAMES.map(name => {
      const panel = buildTheme(name, variant, settings.separator);
      return {
        name, active: name === settings[field],
        runs: styleRow(segments, buildTheme(name, background, settings.separator)),
        accent: toneColor(panel, 'accent'),
      };
    }),
  };
}

/** Page two's permission, context and token rows. Pure functions; every read happens in register.js. */

export const EMPTY_TOKENS = {input:0, output:0, cacheRead:0, cacheWrite:0};

/** Adds one model request's usage. A request that reports none leaves the total as it was. */
export function addUsage(total, usage) {
  if (!usage) return total;
  return {
    input: total.input + (usage.input_tokens ?? 0),
    output: total.output + (usage.output_tokens ?? 0),
    cacheRead: total.cacheRead + (usage.cache_read_input_tokens ?? 0),
    cacheWrite: total.cacheWrite + (usage.cache_creation_input_tokens ?? 0),
  };
}

const oneDecimal = value => value.toFixed(1).replace(/\.0$/, '');

export function formatTokens(n) {
  if (n < 1000) return String(n);
  if (n < 10000) return `${oneDecimal(n / 1000)}k`;
  const thousands = Math.round(n / 1000);
  return thousands < 1000 ? `${thousands}k` : `${oneDecimal(n / 1000000)}M`;
}

/**
 * How full the context is, on the scale the status line uses. The host's own `percent` divides by the model's whole
 * window, but the status line divides the same tokens by the window auto-compaction works in, which can be much
 * smaller. The breakdown's own total is not used: it adds estimates the status line does not count.
 */
export function contextFill(context) {
  if (!context) return null;
  const {percent, tokens, window, breakdown} = context;
  const limit = breakdown?.rawMaxTokens;
  if (!Number.isFinite(tokens) || !(Number.isFinite(limit) && limit > 0)) return {percent, tokens, window};
  return {percent: Math.min(100, Math.round(tokens / limit * 100)), tokens, window: limit};
}

/**
 * The name the status line shows (`Opus 5.6`), or the full id when Claude Code has no name for the model. `named` is
 * what the last usage read said; right after a switch it still names the model before, so its id has to match.
 */
export function shortModel(model, named) {
  const label = named?.id === model && typeof named?.label === 'string' ? named.label.trim() : '';
  return label || model;
}

export function formatContext(context) {
  const {percent, tokens, window} = context ?? {};
  if (![percent, tokens, window].every(Number.isFinite)) return '未知';
  return `${Math.round(percent)}%（${formatTokens(tokens)} / ${formatTokens(window)}）`;
}

export function modeLabel(mode) {
  if (!mode) return '未知';
  // The host shows `default` as Manual, so both names are given.
  return mode === 'default' ? 'default（Manual）' : mode;
}

/** Whole percent of a quota window still left. An exceeded limit reports past 100 used, which reads as none left. */
export function percentLeft(percentUsed) {
  return Number.isFinite(percentUsed) ? Math.max(0, Math.round(100 - percentUsed)) : null;
}

export function quotaTone(left) {
  if (left <= 20) return 'danger';
  return left <= 40 ? 'warning' : 'success';
}

/**
 * The folded row's cost. Always an estimate, hence the tilde; a question mark says part of it was priced at another
 * model's rates. Null when it would read as zero.
 */
export function formatCost(cost) {
  if (!(cost?.usd >= 0.005)) return null;
  return `~$${cost.usd.toFixed(2)}${cost.hasUnknownPrice ? '?' : ''}`;
}

export const PERMISSION_HELP = [
  '對話中：Shift+Tab 循環切換。dontAsk 不在循環裡；bypassPermissions 要啟動時已啟用才在。',
  '預設值：~/.claude/settings.json 的 permissions.defaultMode。auto、bypassPermissions 寫在專案設定檔不會生效。',
  '啟動時：claude --permission-mode <模式>。',
];

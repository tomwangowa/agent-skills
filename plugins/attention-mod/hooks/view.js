import {EMPTY_TOKENS, formatContext, formatTokens, modeLabel, percentLeft, PERMISSION_HELP} from './usage.js';
import {VERSION} from './meta.js';

/** Local wall-clock HH:MM for a clock reading in milliseconds; follows the host time zone. */
export function clockTime(ms) {
  const d = new Date(ms);
  return `${String(d.getHours()).padStart(2,'0')}:${String(d.getMinutes()).padStart(2,'0')}`;
}

/** A note's label is just its door name, so only its excerpt says what it is; it keeps one at any age. */
const ALWAYS_EXCERPT_DOORS = new Set(['note']);

/** Shown under the inputs: attention-mod never registers these doors, because sec-default would pass them over with a notice. */
export const INPUT_GAP_NOTE = '以下幾類 attention-mod 不接收，所以不會顯示：hook-context（SessionStart 注入）、attachment（附件）、compaction、tool-message、note。';

/** Newest first; only the two newest keep an excerpt to limit pane height, plus any door that cannot name itself. */
export function inputRows(state) {
  const items = [...state.inputs].reverse().map((i, index) => ({text:`${clockTime(i.at)} ${i.kind} · ${i.origin}`, excerpt:index < 2 || ALWAYS_EXCERPT_DOORS.has(i.door) ? (i.excerpt ?? null) : null}));
  const empty = items.length ? null : state.inputsSince === null ? '尚無' : `尚無（${clockTime(state.inputsSince)} 起記錄）`;
  return {label:'外部輸入', empty, items};
}

/** Input rows as drawable nodes. Both lines wrap rather than truncate: the pane is narrow and the cut-off part is
 * the useful part. A Box carries the indent because wrapped continuation lines would otherwise start flush left. */
export function inputRowNodes(rows, {Box, Text}, indent) {
  return rows.flatMap(i => [
    Box({paddingLeft:indent, children:[Text({wrap:'wrap', children:i.text})]}),
    ...(i.excerpt ? [Box({paddingLeft:indent + 2, children:[Text({dimColor:true, wrap:'wrap', children:`「${i.excerpt}」`})]})] : []),
  ]);
}

const seconds = (now, at) => Math.max(0, Math.floor((now - at) / 1000));

/** Elapsed seconds as hours, minutes and seconds; leading zero units are dropped, so 42 秒 and 3 分 5 秒 stay short. */
export function formatElapsed(total) {
  const units = [[Math.floor(total / 3600), '時'], [Math.floor(total % 3600 / 60), '分'], [total % 60, '秒']];
  while (units.length > 1 && units[0][0] === 0) units.shift();
  return units.map(([n, unit]) => `${n} ${unit}`).join(' ');
}

/** Live-section tone: a wait outranks a running tool, because "needs you" is what a glance must catch. */
export function liveTone(state) {
  if (state.waits.length) return 'warning';
  if (state.activities.length) return 'success';
  return 'muted';
}

/** Action dot: a running tool, else a failed last tool, else quiet. */
export function actionDot(state) {
  if (state.activities.length) return 'success';
  if (state.lastTool?.status === 'error') return 'danger';
  return 'muted';
}

/**
 * Observed state as sections; tones stay semantic so each layout picks its own colours. The worktree, subagent and
 * session sections appear only when the caller passes something for them. `frame` is the border's tone where it differs
 * from the text's: page two shows the theme in its frames only, because labels in the accent are hard to read on the
 * dock's grey.
 */
export function paneRows(state, now, extras = {}) {
  const {worktree = null, agents = null, agentsExpanded = false, permissionExpanded = false, session = null} = extras;
  const summary = state.summary;
  const active = state.activities;
  let action = state.turnStatus === 'ended' ? '本回合已結束' : state.turnStatus === 'active' ? '本回合進行中，尚無執行中工具' : '尚未觀測到工作動作';
  if (active.length) action = active.length === 1 ? `正在執行 ${active[0].label}` : `共 ${active.length} 個工具執行中：${active.slice(0,3).map(a => a.tool).join('、')}`;
  let attention = state.waitUnknown ? '等待狀態不明' : '目前沒有待回覆訊號';
  if (state.waits.length) attention = state.waits.some(w => w.kind === 'question') ? '有問題等你回答' : '有權限通知，請確認原生授權介面';
  const notes = [];
  if (summary && state.summaryRevision !== state.revision) notes.push({text:'有新活動，摘要待更新', tone:'muted'});
  if (state.summaryError) notes.push({text:'摘要更新失敗', tone:'danger'});
  const inputs = inputRows(state);
  const worktreeSection = worktree ? [{id:'worktree', label:'工作樹', tone:'muted', frame:'accent', meta:null, notes:[], rows:[{label:'工作目錄', text:worktree.path}, {label:'分支', text:worktree.branch}]}] : [];
  const agentsSection = agents ? [agentsSectionOf(agents, agentsExpanded)] : [];
  const sessionSections = session ? sessionSectionsOf(session, permissionExpanded) : [];
  return {title:`你到底在忙什麼？ v${VERSION}`, sections:[
    ...worktreeSection,
    {id:'summary', label:'摘要', tone:'accent', meta:state.snapshotAt === null ? null : `脈絡與證據更新：${formatElapsed(seconds(now, state.snapshotAt))}前`, notes, rows:[
      {label:'目標', text:summary?.goal?.text ?? '目的尚不清楚'},
      {label:'脈絡', text:summary?.context?.text ?? '尚無摘要'},
      {label:'證據', text:summary?.evidence?.text ?? '尚無摘要'},
    ]},
    {id:'live', label:'即時', tone:liveTone(state), meta:state.lastEventAt === null ? null : `距離最近事件：${formatElapsed(seconds(now, state.lastEventAt))}`, notes:[], rows:[
      {label:'動作', text:action, dot:actionDot(state)},
      {label:'需要你', text:attention, dot:state.waits.length ? 'warning' : 'muted'},
    ]},
    ...agentsSection,
    {id:'inputs', label:inputs.label, tone:'input', meta:inputs.items.length ? `${inputs.items.length} 筆` : null, notes:[{text:INPUT_GAP_NOTE, tone:'muted'}], empty:inputs.empty, rows:inputs.items},
    ...sessionSections,
  ]};
}

const WINDOW_LABELS = {five_hour: '5 小時', seven_day: '7 天'};

function leftText(percentUsed) {
  const left = percentLeft(percentUsed);
  return left === null ? '未知' : `剩餘 ${left}%`;
}

/**
 * The model, permission, token and quota sections. Only drawn when the caller passes session reads; an unknown value
 * says 未知 or 尚無讀數.
 */
function sessionSectionsOf({model, effort, rateLimits, skills, mcpTools, mode = null, context = null, cost = null, tokens = EMPTY_TOKENS}, permissionExpanded) {
  const modelSection = {id:'model', label:'模型', tone:'muted', frame:'accent', meta:null, notes:[], rows:[
    {label:'模型', text:model ?? '未知'},
    {label:'努力程度', text:effort == null ? '未知' : String(effort)},
  ]};
  const windows = rateLimits?.length
    ? rateLimits.map(limit => ({label:`額度（${WINDOW_LABELS[limit.kind] ?? limit.kind}）`, text:leftText(limit.percentUsed)}))
    : [{label:'額度', text:'尚無讀數'}];
  const usageSection = {id:'usage', label:'額度與載入', tone:'muted', frame:'accent', meta:null, notes:[], rows:[
    ...windows,
    {label:'已載入 skill', text:skills ? `${skills.loaded} / ${skills.total}` : '未知'},
    {label:'MCP 工具', text:mcpTools == null ? '未知' : `${mcpTools} 個`},
  ]};
  const permissionSection = {id:'permission', label:'權限', tone:'muted', frame:'accent', meta:null,
    rows:[{label:'權限模式', text:modeLabel(mode)}],
    notes:['Shift+Tab 切換', ...(permissionExpanded ? PERMISSION_HELP : [])].map(text => ({text, tone:'muted'})),
    toggle:{id:'permissionHelp', expanded:permissionExpanded, open:'設定方式', close:'收起設定方式'}};
  const tokenSection = {id:'tokens', label:'用量', tone:'muted', frame:'accent', meta:null,
    rows:[
      {label:'Context', text:formatContext(context)},
      {label:'Token', text:`輸入 ${formatTokens(tokens.input)}、輸出 ${formatTokens(tokens.output)}、快取讀 ${formatTokens(tokens.cacheRead)}、快取寫 ${formatTokens(tokens.cacheWrite)}`},
      {label:'花費', text:Number.isFinite(cost?.usd) ? `$${cost.usd.toFixed(2)}（整個對話的估計${cost.hasUnknownPrice ? '，含價格未知的模型' : ''}）` : '未知'},
    ],
    notes:[{text:'Token 是面板載入、/clear 或 /resume 起累計', tone:'muted'}]};
  return [modelSection, permissionSection, tokenSection, usageSection];
}

/** Which sections each page draws, in page order. Pages three (Theme) and four (Quick Notes) draw their own content. */
const PAGE_SECTIONS = {1: ['summary', 'live', 'agents', 'inputs'], 2: ['worktree', 'model', 'permission', 'tokens', 'usage'], 3: [], 4: []};

/** The page a /attention argument names: only exactly 1 to 4 once trimmed; anything else keeps the current page. */
export function pageFromArgs(args) {
  const word = String(args ?? '').trim();
  return ['1', '2', '3', '4'].includes(word) ? Number(word) : null;
}

/** The sections a page draws, in page order. A section the read did not produce is absent, not blank. */
export function pageSections(view, page) {
  return PAGE_SECTIONS[page].map(id => sectionById(view, id)).filter(Boolean);
}

/** The subagent section: one count while collapsed, and the listed rows only when the person expands it. */
function agentsSectionOf(agents, expanded) {
  const summary = agents.failed ? '無法讀取' : `${agents.runningCount} 個執行中`;
  const rows = expanded && !agents.failed ? agents.rows.map(r => ({label:r.type, text:`${r.description}（${r.status}）`})) : [];
  return {id:'agents', label:'子代理', tone:'muted', meta:null, toggle:{id:'agents', expanded, open:'展開子代理', close:'收起子代理'}, summary, notes:[{text:`子代理：${summary}`, tone:'muted'}], rows};
}

/** A section by id, so layouts never depend on section order. */
export function sectionById(view, id) {
  return view.sections.find(s => s.id === id);
}

/**
 * The pending wait when there is one, otherwise the action. The folded row takes its 需要你 text from here: a folded
 * panel that hid a waiting question would defeat what the panel is for.
 */
export function collapsedLine(view) {
  const live = sectionById(view, 'live');
  const [action, attention] = live.rows;
  return {...(attention.dot === 'warning' ? attention : action), tone:live.tone};
}

/** Fields in the flat layout's 0.2.0 order, each carrying its section tone. */
export function inlineFields(view) {
  const summary = sectionById(view, 'summary');
  const live = sectionById(view, 'live');
  const [goal, context, evidence] = summary.rows;
  const [action, attention] = live.rows;
  const fromSummary = row => ({...row, tone:summary.tone});
  const fromLive = row => ({...row, tone:live.tone});
  const fields = [fromSummary(goal), fromSummary(context), fromLive(action), fromSummary(evidence), fromLive(attention)];
  const worktree = sectionById(view, 'worktree');
  const agents = sectionById(view, 'agents');
  // The new lines sit below 需要你, so the pending question keeps the row it had in 0.2.0.
  if (worktree) fields.push({label:'工作樹', text:`${worktree.rows[0].text}（${worktree.rows[1].text}）`, tone:'muted'});
  if (agents) fields.push({label:'子代理', text:agents.summary, tone:'muted'});
  return fields;
}

/** Bottom lines of the flat layout, in the 0.2.0 order. */
export function footerNotes(view) {
  const summary = sectionById(view, 'summary');
  const live = sectionById(view, 'live');
  return [...(summary.meta ? [{text:summary.meta, tone:'muted'}] : []), ...summary.notes, ...(live.meta ? [{text:live.meta, tone:'muted'}] : [])];
}

/** Plain-text form of the flat layout. */
export function paneLines(state, now, extras = {}) {
  const view = paneRows(state, now, extras);
  const inputs = sectionById(view, 'inputs');
  const inputLines = [`${inputs.label}：${inputs.empty ?? ''}`, ...inputs.rows.flatMap(i => [`  ${i.text}`, ...(i.excerpt ? [`    「${i.excerpt}」`] : [])]), ...inputs.notes.map(n => `  ${n.text}`)];
  return [view.title, '', ...inlineFields(view).map(f => `${f.label}：${f.text}`), ...inputLines, '', ...footerNotes(view).map(n => n.text)];
}

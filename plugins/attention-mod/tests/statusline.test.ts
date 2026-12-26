import {test, expect} from 'claude-code/testing';
import {stripControls, contextTone, statusSegments, segmentsText, segmentsAnsi, styleRow} from '../hooks/statusline.js';
import {buildTheme} from '../hooks/theme.js';

const full = {waiting:'有問題等你回答', model:'claude-opus-5-6', effort:'high', branch:'main', cwd:'/a/agent-skills', percent:12};
const empty = {waiting:null, model:null, effort:null, branch:null, cwd:null, percent:null};

test('fields come in order and plain text joins them', () => {
  expect(statusSegments(full,{hint:true}).map(s=>s.key)).toEqual(['waiting','model','dir','branch','context','hint']);
  expect(segmentsText(statusSegments(full,{hint:true}))).toBe('需要你：有問題等你回答 | claude-opus-5-6 (high) | agent-skills | main | ctx 12% | /attention 打開面板');
});

test('missing values drop their field', () => {
  expect(segmentsText(statusSegments({...empty, model:'m', cwd:'/a/b'},{hint:false}))).toBe('m | b');
  expect(statusSegments(empty,{hint:false})).toEqual([]);
});

test('the root directory keeps a name and a zero percent is still shown', () => {
  expect(segmentsText(statusSegments({...empty, cwd:'/', percent:0},{hint:false}))).toBe('/ | ctx 0%');
});

test('context colour thresholds', () => {
  expect([59,60,79,80].map(contextTone)).toEqual(['success','warning','warning','danger']);
});

test('control characters never reach the line', () => {
  expect(stripControls('a\u001b[31mb\nc\u0085d')).toBe('a[31mbcd');
  const out = segmentsText(statusSegments({...full, branch:'a\u001b[31mb\nc', cwd:'/x/d\u0007e', model:'m\rn', waiting:'w\tz'},{hint:false}));
  expect(out).not.toMatch(/[\u0000-\u001f\u007f-\u009f]/);
});

test('ansi colours each field and resets after it', () => {
  const out = segmentsAnsi(statusSegments(full,{hint:true}));
  expect(out).toContain('\u001b[33;1m需要你：有問題等你回答\u001b[0m');
  expect(out).toContain('\u001b[36mclaude-opus-5-6\u001b[0m\u001b[2m (high)\u001b[0m');
  expect(out).toContain('\u001b[35mmain\u001b[0m');
  expect(out).toContain('\u001b[1magent-skills\u001b[0m');
  expect(out).toContain('\u001b[32mctx 12%\u001b[0m');
  expect(out).toContain('\u001b[2m | \u001b[0m');
  expect(out).toContain('\u001b[2m/attention 打開面板\u001b[0m');
});

test('a Windows path shows its folder name, and a backslash inside a POSIX name is left alone', () => {
  const dir = cwd => segmentsText(statusSegments({...empty, cwd},{hint:false}));
  expect(['C:\\work\\me\\proj','C:/work/me/proj','\\\\host\\share\\proj','/a/odd\\name'].map(dir)).toEqual(['proj','proj','proj','odd\\name']);
});

const warm = buildTheme('暖流','dark','跟著 theme');
const warmLight = buildTheme('暖流','light','跟著 theme');
const runWith = (runs, text) => runs.find(run => run.text.includes(text));

test('the warm row pads each block but the start of the first, separates blocks and leaves the hint plain', () => {
  const runs = styleRow(statusSegments(full,{hint:true}), warm);
  expect(runs.map(r=>r.text).join('')).toBe('需要你：有問題等你回答  ‹‹‹  claude-opus-5-6 (high)  ‹‹‹  agent-skills  ‹‹‹  main  ‹‹‹  ctx 12%  /attention 打開面板');
  expect(runWith(runs,'需要你')).toMatchObject({color:'#000000',background:'#ffd400',bold:true});
  expect(runWith(runs,'main')).toMatchObject({color:'#000000',background:'#ffffff'});
  expect(runWith(runs,'(high)')).toMatchObject({color:'#595959',background:'#ffffff'});
  expect(runWith(runs,'agent-skills')).toMatchObject({color:'#ffffff',background:'#000000',bold:true});
  expect(runWith(runs,'‹‹‹')).toMatchObject({text:' ‹‹‹ ',color:'#000000',background:'#ff8c00',bold:true});
  expect(runs.at(-1)).toEqual({text:' /attention 打開面板',dim:true});
});

test('the first block starts at the left edge, whichever field it is', () => {
  const start = facts => styleRow(statusSegments({...empty,...facts},{hint:true}), warm)[0];
  expect(start({model:'Opus 5.6'})).toEqual({text:'Opus 5.6 ',color:'#000000',background:'#ffffff'});
  expect(start({model:'Opus 5.6', effort:'high'}).text).toBe('Opus 5.6');
  expect(start({cwd:'/a/proj', branch:'main'}).text).toBe('proj ');
});

test('context keeps its warning colours on the black block', () => {
  const colour = percent => runWith(styleRow(statusSegments({...empty,percent},{hint:false}), warm),'ctx').color;
  expect([12,68,91].map(colour)).toEqual(['#5fd75f','#ffd400','#ff6b6b']);
});

test('the light variant swaps the white blocks for pale orange', () => {
  expect(runWith(styleRow(statusSegments(full,{hint:false}), warmLight),'main').background).toBe('#ffe0b0');
});

test('a field keeps its colours when a neighbour is missing', () => {
  const styleOf = facts => { const {text, ...style} = runWith(styleRow(statusSegments(facts,{hint:false}), warm),'ctx'); return style; };
  expect(styleOf({...full, branch:null})).toEqual(styleOf(full));
});

test('the three outputs share the chosen separator', () => {
  const segments = statusSegments(full,{hint:false});
  expect(segmentsAnsi(segments, warm)).toContain('\u001b[38;2;0;0;0;48;2;255;255;255m');
  expect(segmentsAnsi(segments, warm)).toContain(' ‹‹‹ ');
  expect(segmentsText(segments, warm)).toBe('需要你：有問題等你回答 ‹‹‹ claude-opus-5-6 (high) ‹‹‹ agent-skills ‹‹‹ main ‹‹‹ ctx 12%');
  for (const mark of ['‹‹‹','<<','/','|','~~']) {
    const theme = buildTheme('預設','dark',mark);
    expect(segmentsText(segments, theme)).toContain(`agent-skills ${mark} main`);
    expect(segmentsAnsi(segments, theme)).toContain(`\u001b[2m ${mark} \u001b[0m`);
  }
});

test('control characters never reach a themed run', () => {
  const runs = styleRow(statusSegments({...full, branch:'a\u001b[31mb\nc'},{hint:false}), warm);
  expect(runs.map(r=>r.text).join('')).not.toMatch(/[\u0000-\u001f\u007f-\u009f]/);
});

test('an empty row has no runs', () => {
  expect(styleRow([], warm)).toEqual([]);
});

const row = facts => segmentsText(statusSegments({...empty,...facts},{hint:false}));
const quotas = (five, seven) => [{kind:'seven_day',percentUsed:seven},{kind:'five_hour',percentUsed:five}];

test('a subscription shows quota left after context, five hours first, and no cost', () => {
  expect(row({percent:12, rateLimits:quotas(3,10), cost:{usd:5}})).toBe('ctx 12% | 5h left 97% | 7d left 90%');
});

test('without a subscription quota the cost is shown, a gateway spend limit included', () => {
  expect(row({percent:12, rateLimits:[], cost:{usd:5.849}})).toBe('ctx 12% | ~$5.85');
  expect(row({rateLimits:[{kind:'spend_limit',percentUsed:10}], cost:{usd:5.849, hasUnknownPrice:true}})).toBe('~$5.85?');
  expect(row({rateLimits:null, cost:null})).toBe('');
});

test('an unreadable quota drops only its own field', () => {
  expect(row({rateLimits:quotas(NaN,10)})).toBe('7d left 90%');
});

test('quota and cost have colours in both themes', () => {
  const styled = (facts, theme) => styleRow(statusSegments({...empty,...facts},{hint:false}), theme);
  const facts = {rateLimits:quotas(85,65)};
  expect(styled(facts).filter(r=>r.text.includes('left')).map(r=>r.color)).toEqual(['red','yellow']);
  expect(styled(facts, warm).filter(r=>r.text.includes('left'))).toEqual([
    {text:'5h left 15% ',color:'#ff6b6b',background:'#000000'},
    {text:' 7d left 35% ',color:'#ffd400',background:'#000000'},
  ]);
  expect(styled({cost:{usd:5.849}}, warm)).toEqual([{text:'~$5.85 ',color:'#000000',background:'#ffffff'}]);
});

const FOLDER='\uf07b', BRANCH='\uf418', GAUGE='\uf0e4', CLOCK='\uf017', CALENDAR='\uf073', CHIP='\uf2db', DOLLAR='\uf155';
const icons = name => buildTheme(name,'dark','圖示');

test('with icons, each separator is the icon of the field after it', () => {
  const segments = statusSegments({...full, waiting:null, rateLimits:quotas(1,12)},{hint:false});
  expect(segmentsText(segments, icons('預設'))).toBe(`claude-opus-5-6 (high) ${FOLDER}  agent-skills ${BRANCH}  main ${GAUGE}  ctx 12% ${CLOCK}  5h left 99% ${CALENDAR}  7d left 88%`);
  expect(styleRow(segments, icons('暖流')).filter(r=>r.background==='#ff8c00').map(r=>r.text)).toEqual([FOLDER,BRANCH,GAUGE,CLOCK,CALENDAR].map(icon=>` ${icon}  `));
});

test('a missing field takes its icon with it, and the first field has none', () => {
  expect(segmentsText(statusSegments({...empty, model:'m', percent:12},{hint:false}), icons('預設'))).toBe(`m ${GAUGE}  ctx 12%`);
  expect(segmentsText(statusSegments({...empty, cwd:'/a/b', branch:'main'},{hint:false}), icons('預設'))).toBe(`b ${BRANCH}  main`);
});

test('the model has an icon behind the waiting field, and the cost has its own', () => {
  const segments = statusSegments({...empty, waiting:'w', model:'m', cost:{usd:5}},{hint:false});
  expect(segmentsText(segments, icons('預設'))).toBe(`需要你：w ${CHIP}  m ${DOLLAR}  ~$5.00`);
});

test('the hint has no icon: the default theme keeps its line, the warm one its space', () => {
  const segments = statusSegments({...empty, model:'m'},{hint:true});
  const shown = name => styleRow(segments, icons(name)).map(r=>r.text).join('');
  expect(shown('預設')).toBe('m | /attention 打開面板');
  expect(shown('暖流')).toBe('m  /attention 打開面板');
});

test('the status line and the plain text draw the same icons, dim in the default theme', () => {
  const segments = statusSegments(full,{hint:false});
  for (const icon of [CHIP,FOLDER,BRANCH,GAUGE]) {
    expect(segmentsText(segments, icons('預設'))).toContain(` ${icon}  `);
    expect(segmentsAnsi(segments, icons('預設'))).toContain(`\u001b[2m ${icon}  \u001b[0m`);
  }
});

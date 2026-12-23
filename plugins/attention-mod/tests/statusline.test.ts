import {test, expect} from 'claude-code/testing';
import {stripControls, contextTone, statusSegments, segmentsText, segmentsAnsi} from '../hooks/statusline.js';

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

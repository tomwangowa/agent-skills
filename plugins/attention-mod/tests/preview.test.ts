import {test, expect} from 'claude-code/testing';
import {previewModel} from '../hooks/preview.js';
import {settingsFrom} from '../hooks/theme.js';

const facts = {waiting:'有問題等你回答', model:'claude-opus-5-6', effort:'high', branch:'main', cwd:'/r/agent-skills', percent:12, rateLimits:[{kind:'five_hour',percentUsed:3}], cost:{usd:5}};
const dark = {background:'dark', reason:'依 Claude Code 主題 dark-ansi'};
const textOf = theme => theme.runs.map(run => run.text).join('');

test('the preview covers the background in use and says how it was picked', () => {
  const model = previewModel(facts, settingsFrom(), dark);
  expect(model).toMatchObject({heading:'深色使用中：預設（依 Claude Code 主題 dark-ansi）', applyLabel:'套用到深色', field:'darkTheme'});
  expect(previewModel(facts, settingsFrom(), {background:'light', reason:'依設定'})).toMatchObject({heading:'淺色使用中：預設（依設定）', applyLabel:'套用到淺色', field:'lightTheme'});
});

test('the heading names the theme in use for this background, not the one for the other', () => {
  const settings = settingsFrom({darkTheme:'暖流', lightTheme:'Dracula'});
  expect(previewModel(facts, settings, dark).heading).toBe('深色使用中：暖流（依 Claude Code 主題 dark-ansi）');
  expect(previewModel(facts, settings, {background:'light', reason:'依設定'}).heading).toBe('淺色使用中：Dracula（依設定）');
});

test('only the theme set for this background is active', () => {
  const settings = settingsFrom({darkTheme:'暖流'});
  expect(previewModel(facts, settings, dark).themes.map(t => [t.name, t.active])).toEqual([['預設',false],['暖流',true],['Catppuccin',false],['Dracula',false],['Tokyo Night',false],['Everforest',false],['Rosé Pine',false]]);
  expect(previewModel(facts, settings, {background:'light', reason:''}).themes.filter(t => t.active).map(t => t.name)).toEqual(['預設']);
});

test('each sample is the directory, branch and context in that theme, with the chosen separator', () => {
  expect(previewModel(facts, settingsFrom(), dark).themes.slice(0,2).map(textOf)).toEqual(['agent-skills | main | ctx 12%', ' agent-skills  ‹‹‹  main  ‹‹‹  ctx 12% ']);
  expect(previewModel(facts, settingsFrom({separator:'/'}), dark).themes.slice(0,2).map(textOf)).toEqual(['agent-skills / main / ctx 12%', ' agent-skills  /  main  /  ctx 12% ']);
});

test('the name is in the panel accent, in the shades of the place the preview is drawn in', () => {
  const warm = (background, variant) => previewModel(facts, settingsFrom(), {background, reason:''}, variant).themes[1];
  expect(warm('dark').accent).toBe('#ff8c00');
  expect(warm('light').accent).toBe('#b24a00');
  // A dark dock on a light terminal: the name for the dock, the sample row for the terminal.
  expect(warm('light','dark').accent).toBe('#ff8c00');
  expect(warm('light','dark').runs.find(run => run.text.includes('main')).background).toBe('#ffe0b0');
});

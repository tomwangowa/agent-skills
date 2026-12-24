import {test, expect} from 'claude-code/testing';
import {colorFor, THEME_NAMES, settingsFrom, resolveBackground, buildTheme, activeTheme, toneColor} from '../hooks/theme.js';

test('each semantic tone maps to a named terminal colour, muted to the terminal default', () => {
  expect(['accent','success','warning','danger','muted','input'].map(colorFor)).toEqual(['cyan','green','yellow','red',undefined,'magenta']);
});
test('unknown tones fall back to the terminal default instead of throwing', () => {
  expect(colorFor('sparkly')).toBe(undefined);
  expect(colorFor(undefined)).toBe(undefined);
  expect(colorFor('toString')).toBe(undefined);
});

test('the status row has its own tones for model and branch', () => {
  expect(['model','branch'].map(colorFor)).toEqual(['cyan','magenta']);
});

const FOLLOW='跟著 theme';

test('a missing or unknown setting falls back to its default',()=>{
  const defaults={darkTheme:'預設',lightTheme:'預設',background:'自動',separator:FOLLOW};
  expect(settingsFrom(undefined)).toEqual(defaults);
  expect(settingsFrom({darkTheme:'nope',lightTheme:7,background:'toString',separator:'│'})).toEqual(defaults);
  const chosen={darkTheme:'暖流',lightTheme:'暖流',background:'淺色',separator:'~~'};
  expect(settingsFrom(chosen)).toEqual(chosen);
});

test('the background follows the Claude Code theme unless it is set by hand',()=>{
  expect(['dark-ansi','light','auto',null].map(t=>resolveBackground('自動',t).background)).toEqual(['dark','light','dark','dark']);
  expect(resolveBackground('自動','dark-ansi').reason).toBe('依 Claude Code 主題 dark-ansi');
  expect(resolveBackground('自動','auto').reason).toBe('無法判斷，當成深色');
  expect(resolveBackground('深色','light').background).toBe('dark');
});

test('the dock variant follows only the Claude Code theme, and the background when that says nothing',()=>{
  expect(resolveBackground('淺色','dark')).toEqual({background:'light',dock:'dark',reason:'依設定'});
  expect(resolveBackground('深色','light-ansi').dock).toBe('light');
  expect(resolveBackground('淺色','auto').dock).toBe('light');
});

test('the warm theme has its own accent and input colours for each background',()=>{
  const colours=background=>['accent','input'].map(tone=>toneColor(buildTheme('暖流',background,FOLLOW),tone));
  expect(colours('dark')).toEqual(['#ff8c00','#ffffff']);
  expect(colours('light')).toEqual(['#b24a00','#000000']);
});

test('status colours mean the same in every theme',()=>{
  for(const name of THEME_NAMES) for(const background of ['dark','light']) {
    const theme=buildTheme(name,background,FOLLOW);
    expect(['success','warning','danger','muted','toString'].map(tone=>toneColor(theme,tone))).toEqual(['green','yellow','red',undefined,undefined]);
  }
});

test('the default theme maps every tone as before',()=>{
  const theme=buildTheme('預設','light',FOLLOW);
  for(const tone of ['accent','success','warning','danger','input','model','branch','muted']) expect(toneColor(theme,tone)).toBe(colorFor(tone));
});

test('the separator comes from the theme unless one is chosen',()=>{
  expect(THEME_NAMES.map(name=>buildTheme(name,'dark',FOLLOW).separator)).toEqual(['|','‹‹‹']);
  expect(THEME_NAMES.map(name=>buildTheme(name,'dark','~~').separator)).toEqual(['~~','~~']);
});

test('the background picks the theme and the variant picks its shades',()=>{
  const settings=settingsFrom({darkTheme:'預設',lightTheme:'暖流'});
  expect(activeTheme(settings,'dark').name).toBe('預設');
  expect(toneColor(activeTheme(settings,'light'),'accent')).toBe('#b24a00');
  expect(toneColor(activeTheme(settings,'light','dark'),'accent')).toBe('#ff8c00');
});

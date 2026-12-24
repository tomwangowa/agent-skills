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
  expect(['預設','暖流','Dracula'].map(name=>buildTheme(name,'dark',FOLLOW).separator)).toEqual(['|','‹‹‹','‹‹‹']);
  for(const name of THEME_NAMES) expect(buildTheme(name,'dark','~~').separator).toBe('~~');
});

test('icons are a setting of their own in every theme, and off unless chosen',()=>{
  expect(settingsFrom({separator:'圖示'}).separator).toBe('圖示');
  for(const name of THEME_NAMES) expect([FOLLOW,'|','圖示'].map(mark=>buildTheme(name,'dark',mark).icons)).toEqual([false,false,true]);
});

test('the background picks the theme and the variant picks its shades',()=>{
  const settings=settingsFrom({darkTheme:'預設',lightTheme:'暖流'});
  expect(activeTheme(settings,'dark').name).toBe('預設');
  expect(toneColor(activeTheme(settings,'light'),'accent')).toBe('#b24a00');
  expect(toneColor(activeTheme(settings,'light','dark'),'accent')).toBe('#ff8c00');
});

test('the themes on offer, in the order the Theme page and /config list them',()=>{
  expect(THEME_NAMES).toEqual(['預設','暖流','Catppuccin','Dracula','Tokyo Night','Everforest','Rosé Pine']);
  for(const name of THEME_NAMES) expect(settingsFrom({darkTheme:name,lightTheme:name})).toMatchObject({darkTheme:name,lightTheme:name});
});

/** WCAG contrast ratio of two #rrggbb colours. */
function contrast(a,b) {
  const luminance=hex=>{
    expect(hex).toMatch(/^#[0-9a-f]{6}$/);
    const [r,g,bl]=[1,3,5].map(at=>parseInt(hex.slice(at,at+2),16)/255).map(v=>v<=0.03928?v/12.92:((v+0.055)/1.055)**2.4);
    return 0.2126*r+0.7152*g+0.0722*bl;
  };
  const [low,high]=[luminance(a),luminance(b)].sort((x,y)=>x-y);
  return (high+0.05)/(low+0.05);
}

test('every block keeps its text readable, in every theme and on both backgrounds',()=>{
  for(const name of THEME_NAMES.filter(name=>name!=='預設')) for(const variant of ['dark','light']) {
    const {blocks,colors}=buildTheme(name,variant,FOLLOW);
    const {model,context,...fields}=blocks.fields;
    const pairs=[
      ['separator',blocks.separator.color,blocks.separator.background],
      ['model',model.color,model.background],['note',blocks.note,model.background],
      ...Object.entries(blocks.tones).map(([tone,color])=>[tone,color,context.background]),
      ...Object.entries(fields).filter(([,field])=>!field.toned).map(([key,field])=>[key,field.color,field.background]),
      ...Object.entries(colors).map(([tone,color])=>[`panel ${tone}`,color,variant==='dark'?'#000000':'#ffffff']),
    ];
    expect(pairs.filter(([,color,background])=>contrast(color,background)<4.5).map(([key])=>`${name} ${variant} ${key}`)).toEqual([]);
  }
});

test('waiting for you is the warning colour in every block theme',()=>{
  for(const name of THEME_NAMES.filter(name=>name!=='預設')) for(const variant of ['dark','light']) {
    const {blocks}=buildTheme(name,variant,FOLLOW);
    expect(blocks.fields.waiting.background).toBe(blocks.tones.warning);
  }
});

test('each theme keeps its own separator, ink block and status colours',()=>{
  // The contrast test cannot tell a swapped colour from the right one, so the published values are pinned here.
  const pinned=Object.fromEntries(THEME_NAMES.filter(name=>name!=='預設').map(name=>{
    const [dark,light]=['dark','light'].map(variant=>buildTheme(name,variant,FOLLOW).blocks);
    const shared=blocks=>[blocks.fields.context.background,blocks.tones.success,blocks.tones.warning,blocks.tones.danger];
    expect(shared(light)).toEqual(shared(dark));
    return [name,[dark.separator.background,light.separator.background,light.separator.color,...shared(dark)]];
  }));
  expect(pinned).toEqual({
    '暖流':['#ff8c00','#ff8c00','#000000','#000000','#5fd75f','#ffd400','#ff6b6b'],
    Catppuccin:['#cba6f7','#8839ef','#eff1f5','#1e1e2e','#a6e3a1','#f9e2af','#f38ba8'],
    Dracula:['#ff79c6','#a3144d','#fffbeb','#282a36','#50fa7b','#f1fa8c','#ff5555'],
    'Tokyo Night':['#7aa2f7','#3760bf','#e1e2e7','#1a1b26','#9ece6a','#e0af68','#f7768e'],
    Everforest:['#a7c080','#93b259','#232a2e','#2d353b','#a7c080','#dbbc7f','#e67e80'],
    'Rosé Pine':['#ebbcba','#d7827e','#191724','#191724','#95b1ac','#f6c177','#eb6f92'],
  });
});

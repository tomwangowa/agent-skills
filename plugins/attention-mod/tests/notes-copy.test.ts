// When the copy button may be pressed and how long its message stands; what gets copied is in the acceptance tests.
import {test,expect} from 'claude-code/testing';
import {host,begin,paneTarget,renderedText} from './fixtures.js';

const KEY='notes:/repo/.git';
const linked=(commonDir='/repo/.git')=>({exitCode:0,stdout:`/repo/.git/worktrees/x\n${commonDir}\nfeat/x\n`,stderr:''});
const treeOf=node=>node && typeof node==='object' ? [node,...(node.children??[]).flatMap(treeOf)] : [];
const button=async pane=>treeOf(await pane.drawn()).find(n=>n.type==='Button' && n.props.key==='note-export');
const type=(pane,text,kind='change')=>pane.input({key:'attention-notes',text,kind});
const answer=text=>({value:{isAnswered:true,text,usage:{}}});

async function openNotes($,on,{stored,...options}={}) {
  const copies=[];
  const surfaces=[];
  on('ui.copy',($,e)=>{ copies.push(e.text); surfaces.push(e.surface); return {value:{isCopied:true}}; });
  const h=host(on,{cwd:()=>'/repo/worktrees/feat-x',git:()=>linked(),store:key=>key===KEY ? stored : undefined,...options});
  await begin($);
  await h.clock.settle();
  await $.command.run({command:'attention',args:'4',origin:{kind:'composer'}});
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await h.clock.settle();
  return {h,pane,copies,surfaces};
}

test('while haiku is at work the button is gone, and what was on the page at the press is copied',async($,on)=>{
  let reply; const waiting=new Promise(resolve=>{ reply=resolve; });
  const {h,pane,copies}=await openNotes($,on,{stored:'a note',model:()=>waiting});
  await pane.press({key:'note-export'});
  expect(await button(pane)).toBeUndefined();
  expect(await renderedText(pane)).toContain('排版中');
  await type(pane,'a note, edited');
  reply(answer('- a note'));
  await h.clock.settle();
  expect(copies).toEqual(['- a note']);
  expect(h.record.models.length).toBe(1);
  expect(await renderedText(pane)).toContain('已複製 Markdown');
});

test('the message goes with the next edit',async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:'a note',model:()=>answer('- a note')});
  await pane.press({key:'note-export'});
  await h.clock.settle();
  expect(await renderedText(pane)).toContain('已複製 Markdown');
  await type(pane,'a note, edited');
  expect(await renderedText(pane)).not.toContain('已複製');
  expect(await button(pane)).toBeDefined();
});

test('the text goes to the clipboard of the surface the button was pressed on, and the message is green',async($,on)=>{
  const {h,pane,surfaces}=await openNotes($,on,{stored:'a note',model:()=>answer('- a note')});
  await pane.press({key:'note-export'});
  await h.clock.settle();
  expect(surfaces).toEqual(['terminal']);
  const message=treeOf(await pane.drawn()).find(n=>n.type==='Text' && n.children?.includes('已複製 Markdown'));
  expect(message.props.color).toBe('green');
});

test('a note over the limit is not sent to the model',async($,on)=>{
  const {pane}=await openNotes($,on,{stored:'a note'});
  await type(pane,'😀'.repeat(32769));
  expect(await button(pane)).toBeUndefined();
});

test('a press in one project still reports there after a visit to another one',async($,on)=>{
  let here='/repo/worktrees/feat-x', common='/repo/.git', reply;
  const waiting=new Promise(resolve=>{ reply=resolve; });
  const {h,pane}=await openNotes($,on,{store:key=>key===KEY ? 'a note' : 'another',cwd:()=>here,git:()=>linked(common),model:()=>waiting});
  await pane.press({key:'note-export'});
  here='/other'; common='/other/.git';
  await h.clock.advance(3000);
  expect(await renderedText(pane)).toContain('另一個專案的筆記排版中');
  reply(answer('- a note'));
  await h.clock.settle();
  expect(await renderedText(pane)).not.toContain('已複製');
  here='/repo/worktrees/feat-x'; common='/repo/.git';
  await h.clock.advance(3000);
  expect(await renderedText(pane)).toContain('已複製 Markdown');
});

test('there is no copy button for a blank note or during a conflict',async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:' \n'});
  expect(await button(pane)).toBeUndefined();
  await type(pane,'mine');
  expect(await button(pane)).toBeDefined();
  h.other.write(KEY,'theirs');
  await h.clock.advance(3000);
  expect(await button(pane)).toBeUndefined();
});

test('the message does not follow the person to another project\'s note',async($,on)=>{
  let here='/repo/worktrees/feat-x', common='/repo/.git';
  const {h,pane}=await openNotes($,on,{stored:undefined,store:()=>'the same text',cwd:()=>here,git:()=>linked(common),model:()=>answer('- the same text')});
  await pane.press({key:'note-export'});
  await h.clock.settle();
  expect(await renderedText(pane)).toContain('已複製 Markdown');
  here='/other'; common='/other/.git';
  await h.clock.advance(3000);
  expect(await renderedText(pane)).not.toContain('已複製');
});

for(const [placement,framed] of [['dock',true],['inline',false]]) test(`the notes page ${framed ? 'has a frame in the theme\'s accent' : 'spends no rows on a frame'} (${placement})`,async($,on)=>{
  const h=host(on,{cwd:()=>'/repo/worktrees/feat-x',git:()=>linked(),store:()=>'a note'});
  await begin($);
  await h.clock.settle();
  await $.command.run({command:'attention',args:'4',origin:{kind:'composer'}});
  const pane=await $.ui.mount(paneTarget('terminal',placement));
  const frames=treeOf(await pane.drawn()).filter(n=>n.props?.borderStyle).map(n=>n.props.borderColor);
  expect(frames).toEqual(framed ? ['cyan'] : []);
});

// What the acceptance tests leave open about sharing a note: who owns a kept text, and what a store that misbehaves may cost.
import {test,expect} from 'claude-code/testing';
import {host,begin,paneTarget,renderedText} from './fixtures.js';

const KEY='notes:/repo/.git';
const linked=(commonDir='/repo/.git')=>({exitCode:0,stdout:`/repo/.git/worktrees/x\n${commonDir}\nfeat/x\n`,stderr:''});
const treeOf=node=>node && typeof node==='object' ? [node,...(node.children??[]).flatMap(treeOf)] : [];
const nodes=async(pane,type)=>treeOf(await pane.drawn()).filter(n=>n.type===type);
const button=async(pane,key)=>(await nodes(pane,'Button')).find(b=>b.props.key===key);
const noteText=async pane=>(await nodes(pane,'Input')).find(i=>i.props.key==='attention-notes')?.props.value;
const type=(pane,text,kind='change')=>pane.input({key:'attention-notes',text,kind});
const drafts=h=>Object.entries(h.storeNow()).filter(([key])=>key!==KEY);

async function openNotes($,on,{stored,...options}={}) {
  const h=host(on,{cwd:()=>'/repo/worktrees/feat-x',git:()=>linked(),store:key=>key===KEY ? stored : undefined,...options});
  await begin($);
  await h.clock.settle();
  await $.command.run({command:'attention',args:'4',origin:{kind:'composer'}});
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await h.clock.settle();
  return {h,pane};
}
async function conflict($,on,{mine='mine',...options}={}) {
  const opened=await openNotes($,on,{stored:'base',...options});
  await type(opened.pane,mine);
  opened.h.other.write(KEY,'theirs');
  await opened.h.clock.advance(3000);
  return opened;
}
const end=$=>$.session.end({reason:'exit',sessionId:'session-one',resume:{}});

test('this session\'s text is in the store while the conflict is open, before anything ends',async($,on)=>{
  const {h,pane}=await conflict($,on);
  expect(drafts(h).map(([,text])=>text)).toEqual(['mine']);
  await type(pane,'mine, longer');
  await h.clock.advance(2000);
  expect(drafts(h).map(([,text])=>text)).toEqual(['mine, longer']);
  expect(h.storeNow()[KEY]).toBe('theirs');
});

for(const [what,meddle] of [['removed',(h,key)=>h.other.remove(key)],['changed',(h,key)=>h.other.write(key,'their edit')]]) {
  test(`a kept text another session ${what} is still in the store after this session ends`,async($,on)=>{
    const {h}=await conflict($,on);
    meddle(h,drafts(h)[0][0]);
    await end($);
    const left=drafts(h).map(([,text])=>text);
    expect(left).toContain('mine');
    if(what==='changed') expect(left).toContain('their edit');
    expect(h.storeNow()[KEY]).toBe('theirs');
  });
}

test('settling a conflict leaves a kept text alone once another session has changed it',async($,on)=>{
  const {h,pane}=await conflict($,on);
  const [key]=drafts(h)[0];
  h.other.write(key,'their edit');
  await pane.press({key:'note-keep-theirs'});
  await h.clock.advance(2000);
  expect(h.storeNow()).toEqual({[KEY]:'theirs',[key]:'their edit'});
});

test('clearing the note while another session saved is a side of the conflict too',async($,on)=>{
  const {h,pane}=await conflict($,on,{mine:''});
  expect(await button(pane,'note-keep-mine')).toBeDefined();
  expect(drafts(h).map(([,text])=>text)).toEqual(['']);
  await pane.press({key:'note-keep-mine'});
  await h.clock.advance(2000);
  expect(h.storeNow()).toEqual({});
});

test('when the other session cleared the note, the page says so and either side can be kept',async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:'base'});
  await type(pane,'mine');
  h.other.remove(KEY);
  await h.clock.advance(3000);
  expect(await renderedText(pane)).toContain('另一份已清空');
  await pane.press({key:'note-keep-mine'});
  await h.clock.advance(1000);
  expect(h.storeNow()).toEqual({[KEY]:'mine'});
});

test('texts left by two sessions are shown one after the other',async($,on)=>{
  const {h,pane}=await openNotes($,on,{storeLeft:{[KEY]:'main',[`notes-draft:${KEY}#a`]:'first',[`notes-draft:${KEY}#b`]:'second'}});
  expect(await noteText(pane)).toBe('first');
  await pane.press({key:'note-keep-theirs'});
  await h.clock.advance(1000);
  expect(await noteText(pane)).toBe('second');
  await pane.press({key:'note-keep-mine'});
  await h.clock.advance(1000);
  expect(h.storeNow()).toEqual({[KEY]:'second'});
});

test('a text left for another project is not shown here',async($,on)=>{
  const {h,pane}=await openNotes($,on,{storeLeft:{[KEY]:'main','notes-draft:notes:/other/.git#a':'elsewhere'}});
  await h.clock.advance(2000);
  expect(await noteText(pane)).toBe('main');
  expect(await button(pane,'note-keep-mine')).toBeUndefined();
});

test('a read that fails while following changes nothing on the page, and the next one catches up',async($,on)=>{
  let broken=false;
  const {h,pane}=await openNotes($,on,{stored:'base',storeRead:()=>{ if(broken) throw new Error('store busy'); }});
  broken=true;
  h.other.write(KEY,'theirs');
  await h.clock.advance(2000);
  expect(await noteText(pane)).toBe('base');
  expect(await renderedText(pane)).not.toContain('失敗');
  broken=false;
  await h.clock.advance(1000);
  expect(await noteText(pane)).toBe('theirs');
});

test('the store is not read again and again while the page is not on screen',async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:'base'});
  const reads=()=>h.record.stored.length;
  for(const leave of [()=>pane.press({key:'toggle-collapse'}),()=>pane.press({key:'page-2'})]) {
    await leave();
    await pane.drawn();
    const before=reads();
    await h.clock.advance(5000);
    expect(reads()).toBe(before);
    await $.command.run({command:'attention',args:'4',origin:{kind:'composer'}});
    if(await button(pane,'page-4') === undefined) await pane.press({key:'toggle-collapse'});
    await pane.drawn();
  }
});

for(const [what,typed] of [['with nothing unsaved',null],['with a text that cannot be saved','mine']]) {
  test(`a store that never answers holds the end of the session for a second at most, ${what}`,async($,on)=>{
    let stuck=false;
    const {h,pane}=await openNotes($,on,{stored:'base',storeRead:()=>stuck ? new Promise(()=>{}) : undefined});
    stuck=true;
    await h.clock.advance(1000);
    if(typed) await type(pane,typed);
    let ended=false;
    void end($).then(()=>{ ended=true; });
    await h.clock.settle();
    expect(ended).toBe(typed === null);
    await h.clock.advance(1000);
    expect(ended).toBe(true);
  });
}

test('a value that is not text is never written over, even when it appears after the note was read',async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:'base'});
  h.other.write(KEY,{newer:'format'});
  await type(pane,'mine','submit');
  await h.clock.advance(2000);
  expect(h.storeNow()[KEY]).toEqual({newer:'format'});
  expect(await noteText(pane)).toBe('mine');
  expect(await renderedText(pane)).toContain('未存');
});

test('opening the page reads the note at once, without waiting for the timer',async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:'base'});
  await pane.press({key:'page-1'});
  h.other.write(KEY,'written meanwhile');
  await pane.press({key:'page-4'});
  await h.clock.settle();
  expect(await noteText(pane)).toBe('written meanwhile');
});

test('a read that began before a save does not bring the older text back',async($,on)=>{
  let release, held=null;
  const {h,pane}=await openNotes($,on,{stored:'base',storeRead:()=>held});
  held=new Promise(resolve=>{ release=resolve; });
  await h.clock.advance(1000);
  held=null;
  await type(pane,'mine','submit');
  release();
  await h.clock.advance(100);
  expect(await noteText(pane)).toBe('mine');
  expect(h.storeNow()).toEqual({[KEY]:'mine'});
});

test('a kept text that was only stored again, unchanged, is still removed once the person picks',async($,on)=>{
  const {h,pane}=await conflict($,on);
  h.other.write(drafts(h)[0][0],'mine');
  await pane.press({key:'note-keep-theirs'});
  await h.clock.advance(1000);
  expect(h.storeNow()).toEqual({[KEY]:'theirs'});
});

test('one read that never answers does not hold back the saves after it',async($,on)=>{
  let stuck=false;
  const {h,pane}=await openNotes($,on,{stored:'base',storeRead:()=>stuck ? new Promise(()=>{}) : undefined});
  stuck=true;
  await h.clock.advance(1000);
  stuck=false;
  await type(pane,'mine','submit');
  await h.clock.advance(4000);
  expect(h.storeNow()).toEqual({[KEY]:'mine'});
});

test('a write that lands after it was given up is not taken for someone else\'s',async($,on)=>{
  let release, held=null;
  const {h,pane}=await openNotes($,on,{stored:'base',storeWrite:()=>held});
  held=new Promise(resolve=>{ release=resolve; });
  await type(pane,'mine','submit');
  await h.clock.advance(3000);
  expect(await renderedText(pane)).toContain('未存');
  held=null;
  release();
  await h.clock.advance(6000);
  expect(h.storeNow()).toEqual({[KEY]:'mine'});
  expect(await button(pane,'note-keep-mine')).toBeUndefined();
  expect(await renderedText(pane)).not.toContain('未存');
});

test('a second press of retry does not take back what was typed after the first',async($,on)=>{
  let fails=true, release, held=null;
  const {h,pane}=await openNotes($,on,{stored:'base',storeRead:()=>{ if(fails) throw new Error('store busy'); return held; }});
  fails=false;
  held=new Promise(resolve=>{ release=resolve; });
  // Two presses on the same drawing; the second one arrives while the first is still reading.
  const presses=[pane.press({key:'retry-notes'}),pane.press({key:'retry-notes'})];
  await h.clock.settle();
  held=null; release();
  await Promise.all(presses);
  await h.clock.settle();
  expect(h.record.stored.length).toBe(2);
  await type(pane,'typed');
  await h.clock.advance(3000);
  expect(await noteText(pane)).toBe('typed');
  expect(h.storeNow()).toEqual({[KEY]:'typed'});
});

test('a text over the limit is still in the store after a conflict nobody settled',async($,on)=>{
  const long='a'.repeat(32769);
  const {h}=await conflict($,on,{mine:long});
  await end($);
  expect(h.storeNow()[KEY]).toBe('theirs');
  expect(drafts(h).map(([,text])=>text)).toEqual([long]);
});

test('a session that only looked at a left text does not bring it back once it was settled elsewhere',async($,on)=>{
  const at=`notes-draft:${KEY}#a`;
  const {h,pane}=await openNotes($,on,{storeLeft:{[KEY]:'main',[at]:'left'}});
  expect(await noteText(pane)).toBe('left');
  h.other.remove(at);
  await end($);
  expect(h.storeNow()).toEqual({[KEY]:'main'});
});

test('a kept text whose write was given up but landed later is not stored twice',async($,on)=>{
  let release, held=null;
  const {h,pane}=await openNotes($,on,{stored:'base',storeWrite:key=>key===KEY ? undefined : held});
  held=new Promise(resolve=>{ release=resolve; });
  await type(pane,'mine');
  h.other.write(KEY,'theirs');
  await h.clock.advance(5000);
  expect(drafts(h)).toEqual([]);
  held=null; release();
  await h.clock.advance(8000);
  expect(drafts(h).map(([,text])=>text)).toEqual(['mine']);
  expect(await renderedText(pane)).not.toContain('未存');
});

test('a left text someone chose to keep stays in the store when that save missed and the session ends',async($,on)=>{
  const at=`notes-draft:${KEY}#a`;
  const {h,pane}=await openNotes($,on,{storeLeft:{[KEY]:'main',[at]:'left'}});
  h.other.remove(at);
  h.other.write(KEY,'main 2');
  await pane.press({key:'note-keep-mine'});
  await h.clock.settle();
  await end($);
  expect(h.storeNow()[KEY]).toBe('main 2');
  expect(drafts(h).map(([,text])=>text)).toEqual(['left']);
});

// A real terminal empties the field on Enter without telling the mod; the test kit does not, so these send what it would.
test('what is typed right after Enter goes behind the note instead of replacing it',async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:'base'});
  await Promise.all([type(pane,'base one','submit'),type(pane,' two')]);
  await h.clock.advance(3000);
  expect(h.storeNow()).toEqual({[KEY]:'base one two'});
  expect(await noteText(pane)).toBe('base one two');
});

test('after Enter the field is drawn empty once and then with the whole note, so the host fills it again',async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:'base'});
  await type(pane,'base one','submit');
  expect(await noteText(pane)).toBe('');
  await h.clock.advance(100);
  expect(await noteText(pane)).toBe('base one');
  // One character on its own: the host left the field empty after all, so it still goes behind the note.
  await type(pane,'x');
  await type(pane,'xy');
  await h.clock.advance(3000);
  expect(h.storeNow()).toEqual({[KEY]:'base onexy'});
  // Filled again, the field sends the whole note, and a removal is a removal.
  await type(pane,'base onex');
  await type(pane,'base');
  await h.clock.advance(3000);
  expect(h.storeNow()).toEqual({[KEY]:'base'});
});

test('typing after Enter does not write over a text another session saved in that moment',async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:'base'});
  h.other.write(KEY,'theirs');
  await type(pane,'base one','submit');
  await type(pane,'x');
  await h.clock.advance(3000);
  expect(Object.values(h.storeNow()).sort()).toEqual(['base onex','theirs']);
});

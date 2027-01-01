// Acceptance tests for the Quick Notes page: what a person sees and what the store holds, never how the code does it.
import {test,expect} from 'claude-code/testing';
import {host,begin,paneTarget,renderedText} from './fixtures.js';

const KEY='notes:/repo/.git';
const linked=(commonDir='/repo/.git')=>({exitCode:0,stdout:`/repo/.git/worktrees/x\n${commonDir}\nfeat/x\n`,stderr:''});
const deferred=()=>{ let resolve; const promise=new Promise(r=>{ resolve=r; }); return {promise,resolve}; };
const treeOf=node=>node && typeof node==='object' ? [node,...(node.children??[]).flatMap(treeOf)] : [];
const nodes=async(pane,type)=>treeOf(await pane.drawn()).filter(n=>!type || n.type===type);
const button=async(pane,key)=>(await nodes(pane,'Button')).find(b=>b.props.key===key);
const noteText=async pane=>(await nodes(pane,'Input')).find(i=>i.props.key==='attention-notes')?.props.value;
/** Everything readable on the page: the drawn text and what each field holds. */
const visible=async pane=>[await renderedText(pane),...(await nodes(pane,'Input')).map(i=>i.props.value ?? '')].join('\n');
const type=(pane,text,kind='change')=>pane.input({key:'attention-notes',text,kind});

/** One session with the notes page open. `stored` is what the project's note held before it started. */
async function openNotes($,on,{stored,target=paneTarget('terminal','inline'),...options}={}) {
  const h=host(on,{cwd:()=>'/repo/worktrees/feat-x',git:()=>linked(),store:key=>key===KEY ? stored : undefined,...options});
  await begin($);
  await h.clock.settle();
  await $.command.run({command:'attention',args:'4',origin:{kind:'composer'}});
  const pane=await $.ui.mount(target);
  await h.clock.settle();
  return {h,pane};
}
const mainWrites=h=>h.record.sets.filter(s=>s.key===KEY).map(s=>s.value);

// --- The tab ---

test('the notes page has the fourth tab, on hotkey 4, and pressing it opens the note',async($,on)=>{
  const h=host(on,{cwd:()=>'/repo/worktrees/feat-x',git:()=>linked(),store:()=>'saved text'});
  await begin($);
  await h.clock.settle();
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  const tab=await button(pane,'page-4');
  expect(tab?.props).toMatchObject({label:'Notes',hotkey:'4'});
  await pane.press({key:'page-4'});
  await h.clock.settle();
  expect((await button(pane,'page-4')).props.label).toBe('● Notes');
  expect(await noteText(pane)).toBe('saved text');
});

// --- Following another session ---

test('text another session saves shows here within two seconds',async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:'base'});
  h.other.write(KEY,'from the other session');
  await h.clock.advance(2000);
  expect(await noteText(pane)).toBe('from the other session');
  h.other.write(KEY,'and again');
  await h.clock.advance(2000);
  expect(await noteText(pane)).toBe('and again');
  expect(mainWrites(h)).toEqual([]);
});

test('a note another session clears empties here too',async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:'base'});
  h.other.remove(KEY);
  await h.clock.advance(2000);
  expect(await noteText(pane)).toBe('');
});

test('opening the page shows what another session saved while it was closed',async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:'base'});
  await pane.press({key:'page-1'});
  await h.clock.advance(3000);
  h.other.write(KEY,'written meanwhile');
  await pane.press({key:'page-4'});
  await h.clock.advance(2000);
  expect(await noteText(pane)).toBe('written meanwhile');
});

test('taking turns never raises a conflict: each side edits what the other last saved',async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:'one'});
  await type(pane,'one two','submit');
  await h.clock.advance(2000);
  h.other.write(KEY,'one two three');
  await h.clock.advance(2000);
  await type(pane,'one two three four','submit');
  await h.clock.advance(2000);
  expect(h.storeNow()[KEY]).toBe('one two three four');
  expect(await button(pane,'note-keep-mine')).toBeUndefined();
});

test('a read that was already under way does not replace what the person typed meanwhile',async($,on)=>{
  let gate=null;
  const {h,pane}=await openNotes($,on,{stored:'base',storeRead:()=>gate?.promise});
  h.other.write(KEY,'theirs');
  gate=deferred();
  await h.clock.advance(2000);
  await type(pane,'mine typed during the read');
  const held=gate; gate=null; held.resolve();
  await h.clock.settle();
  expect(await visible(pane)).toContain('mine typed during the read');
  expect(h.storeNow()[KEY]).toBe('theirs');
});

// --- Both sides changed the note ---

/** This session types while another one saves, so neither text may be lost. */
async function conflict($,on,options={}) {
  const opened=await openNotes($,on,{stored:'base',...options});
  await type(opened.pane,'mine');
  opened.h.other.write(KEY,'theirs');
  await opened.h.clock.advance(3000);
  return opened;
}

test('when both changed the note, both texts are shown and nothing is written until the person picks',async($,on)=>{
  const {h,pane}=await conflict($,on);
  const shown=await visible(pane);
  expect(shown).toContain('mine');
  expect(shown).toContain('theirs');
  expect((await button(pane,'note-keep-mine'))?.props.label).toBe('保留我的');
  expect((await button(pane,'note-keep-theirs'))?.props.label).toBe('採用另一份');
  await h.clock.advance(20000);
  expect(h.storeNow()[KEY]).toBe('theirs');
});

test('保留我的 stores this session\'s text and ends the conflict',async($,on)=>{
  const {h,pane}=await conflict($,on);
  await pane.press({key:'note-keep-mine'});
  await h.clock.advance(2000);
  expect(h.storeNow()).toEqual({[KEY]:'mine'});
  expect(await noteText(pane)).toBe('mine');
  expect(await button(pane,'note-keep-mine')).toBeUndefined();
});

test('採用另一份 keeps the other session\'s text and ends the conflict',async($,on)=>{
  const {h,pane}=await conflict($,on);
  await pane.press({key:'note-keep-theirs'});
  await h.clock.advance(2000);
  expect(h.storeNow()).toEqual({[KEY]:'theirs'});
  expect(await noteText(pane)).toBe('theirs');
  expect(await button(pane,'note-keep-theirs')).toBeUndefined();
});

test('保留我的 does not write over a text saved after the conflict was shown',async($,on)=>{
  const {h,pane}=await conflict($,on);
  h.other.write(KEY,'theirs, newer');
  await pane.press({key:'note-keep-mine'});
  await h.clock.advance(3000);
  expect(h.storeNow()[KEY]).toBe('theirs, newer');
  const shown=await visible(pane);
  expect(shown).toContain('mine');
  expect(shown).toContain('theirs, newer');
});

const forcedSaves={
  'Enter':pane=>type(pane,'mine','submit'),
  'clearing the note':pane=>type(pane,'','submit'),
  'leaving the page':async pane=>{ await type(pane,'mine'); await pane.press({key:'page-1'}); },
};
for(const [what,act] of Object.entries(forcedSaves)) test(`${what} does not write over a text another session saved a moment ago`,async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:'base'});
  h.other.write(KEY,'theirs');
  await act(pane);
  await h.clock.advance(3000);
  expect(h.storeNow()[KEY]).toBe('theirs');
});

test('changing directory with an unsaved note loses neither text',async($,on)=>{
  let here='/repo/worktrees/feat-x', common='/repo/.git';
  const {h,pane}=await openNotes($,on,{stored:'base',cwd:()=>here,git:()=>linked(common)});
  await type(pane,'mine');
  h.other.write(KEY,'theirs');
  here='/other'; common='/other/.git';
  await h.clock.advance(5000);
  expect(h.storeNow()[KEY]).toBe('theirs');
  expect([await visible(pane),...Object.values(h.storeNow())].join('\n')).toContain('mine');
});

let leftBehind=null;
test('ending the session during a conflict keeps both texts in the store',async($,on)=>{
  const {h}=await conflict($,on);
  await $.session.end({reason:'exit',sessionId:'session-one',resume:{}});
  await h.clock.settle();
  leftBehind=h.storeNow();
  expect(leftBehind[KEY]).toBe('theirs');
  expect(Object.values(leftBehind).join('\n')).toContain('mine');
});

test('the next session shows both texts of a conflict nobody settled',async($,on)=>{
  expect(leftBehind).not.toBeNull();
  const {h,pane}=await openNotes($,on,{storeLeft:leftBehind});
  await h.clock.advance(2000);
  const shown=await visible(pane);
  expect(shown).toContain('mine');
  expect(shown).toContain('theirs');
  expect(await button(pane,'note-keep-mine')).toBeDefined();
});

test('the project\'s note stays plain text, which sessions on an older version can still read',async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:'base'});
  await type(pane,'edited','submit');
  await h.clock.advance(2000);
  expect(mainWrites(h)).toEqual(['edited']);
});

// --- Theme ---

const accents=[['預設','深色','dark-ansi','cyan'],['暖流','深色','dark-ansi','#ff8c00'],['暖流','淺色','light','#b24a00'],['Dracula','深色','dark-ansi','#ff79c6'],['Dracula','淺色','light','#a3144d']];
for(const placement of ['dock','inline']) for(const [name,background,claude,accent] of accents) test(`the notes page is drawn in the accent of ${name} on ${background} (${placement})`,{options:{background,[background==='深色' ? 'darkTheme' : 'lightTheme']:name}},async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:'base',target:paneTarget('terminal',placement),configRows:()=>[{key:'theme',value:claude}]});
  await h.clock.advance(5000);
  const colours=(await nodes(pane)).flatMap(n=>[n.props?.color,n.props?.borderColor]).filter(Boolean);
  expect(colours).toContain(accent);
});

// --- Copying as Markdown ---

const NOTE='會議 週三\n預算 3000 元\n溫度 -5 度\n找 Amy 確認';
const TIDY='# 會議\n\n- 會議 週三\n- **預算** 3000 元\n\n## 待辦\n\n1. 找 Amy 確認\n2. 溫度 -5 度';
const answer=text=>({value:{isAnswered:true,text,usage:{}}});

/** Opens the page with `reply` as the model, presses the button, and reports what reached the clipboard. */
async function copyNote($,on,reply,{note=NOTE,isCopied=true}={}) {
  const copies=[];
  on('ui.copy',($,e)=>{ copies.push(e.text); return {value:{isCopied}}; });
  const {h,pane}=await openNotes($,on,{stored:note,model:reply});
  const about=()=>h.record.models.map(m=>m.request).filter(r=>JSON.stringify(r.prompt).includes(JSON.stringify(note.slice(0,20)).slice(1,-1)));
  expect((await button(pane,'note-export'))?.props.label).toBe('複製為 Markdown');
  await pane.press({key:'note-export'});
  await h.clock.settle();
  return {h,pane,copies,about};
}

test('複製為 Markdown asks haiku once and copies its layout when every line of the note is there',async($,on)=>{
  const {pane,copies,about}=await copyNote($,on,()=>answer(TIDY));
  expect(about().length).toBe(1);
  expect(about()[0].model).toBe('haiku');
  expect(about()[0].timeoutMs).toBeGreaterThan(0);
  expect(copies).toEqual([TIDY]);
  expect(await renderedText(pane)).toContain('已複製 Markdown');
});

test('a reply wrapped in one code fence is copied without the fence',async($,on)=>{
  const {copies}=await copyNote($,on,()=>answer('```markdown\n'+TIDY+'\n```'));
  expect(copies).toEqual([TIDY]);
});

const badReplies={
  'drops a line':()=>answer(TIDY.replace('\n1. 找 Amy 確認','')),
  'changes a number':()=>answer(TIDY.replace('3000','300')),
  'loses a minus sign':()=>answer(TIDY.replace('-5','5')),
  'adds a sentence of its own':()=>answer(TIDY+'\n\n以上是整理後的內容。'),
  'is cut short':()=>answer(TIDY.slice(0,TIDY.length-6)),
  'is empty':()=>answer(''),
  'never comes':()=>({value:{isAnswered:false,reason:'api-error',usage:{}}}),
  'is refused':()=>({deny:'model not allowed'}),
};
for(const [what,reply] of Object.entries(badReplies)) test(`when the reply ${what}, the note itself is copied and the page says so`,async($,on)=>{
  const {pane,copies}=await copyNote($,on,reply);
  expect(copies).toEqual([NOTE]);
  const shown=await renderedText(pane);
  expect(shown).toContain('已複製原文');
  expect(shown).not.toContain('已複製 Markdown');
});

test('a line written twice must come back twice',async($,on)=>{
  const {copies}=await copyNote($,on,()=>answer('# 清單\n- 牛奶'),{note:'牛奶\n牛奶'});
  expect(copies).toEqual(['牛奶\n牛奶']);
});

test('a long note asks for a reply long enough to hold it',async($,on)=>{
  const note=Array.from({length:500},(_,i)=>`第 ${i} 行的內容寫在這裡，一共二十個字左右`).join('\n');
  const {about}=await copyNote($,on,()=>answer(note),{note});
  expect(about()[0].maxTokens).toBeGreaterThanOrEqual([...note].length);
  expect(about()[0].maxTokens).toBeLessThanOrEqual(64000);
});

test('a clipboard that refuses is reported, not shown as copied',async($,on)=>{
  const {pane}=await copyNote($,on,()=>answer(TIDY),{isCopied:false});
  const shown=await renderedText(pane);
  expect(shown).toContain('無法複製');
  expect(shown).not.toContain('已複製');
});

test('the note goes to the model only when the button is pressed',async($,on)=>{
  const {h,pane}=await openNotes($,on,{stored:NOTE,model:()=>answer('{}')});
  await $.prompt.submit({text:'work on something',wait:false,origin:{kind:'composer'}});
  await type(pane,`${NOTE}\n再一行`,'submit');
  await h.clock.advance(130000);
  expect(h.record.models.length).toBeGreaterThan(0);
  expect(JSON.stringify(h.record.models)).not.toContain('預算 3000');
});

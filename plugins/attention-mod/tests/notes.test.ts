import {test,expect} from 'claude-code/testing';
import {NOTE_LIMIT,IDLE_MS,RETRY_MS,createNotes,keyFor,draftKey,isDraftOf,entryOf,beginRead,loaded,loadFailed,edit,editSeen,afterEnter,observed,pickSeen,keepMine,keepTheirs,raiseWaiting,isKept,nextStep,saved,draftSaved,writeFailed} from '../hooks/notes.js';

const entry=(text,version=1)=>({text,version});
const ready=(text='',version=1)=>loaded(beginRead('k'),entry(text,version));
/** This session typed "mine" over "base" while another one saved "theirs". */
const conflict=()=>observed(edit(ready('base'),'mine',0),entry('theirs',2));

test('the key is the common dir when there is one, the cwd otherwise, and nothing without a read', ()=>{
  expect(keyFor({commonDir:'/r/.git',cwd:'/x'})).toBe('notes:/r/.git');
  expect(keyFor({commonDir:null,cwd:'/x'})).toBe('notes-cwd:/x');
  expect(keyFor(null)).toBeNull();
});

test('a draft belongs to exactly one note, even when a path holds the divider', ()=>{
  const key=draftKey('notes-cwd:/a#b','id1');
  expect(isDraftOf(key,'notes-cwd:/a#b')).toBe(true);
  expect(isDraftOf(key,'notes-cwd:/a')).toBe(false);
  expect(isDraftOf('notes-cwd:/a#b','notes-cwd:/a')).toBe(false);
});

test('nothing is saved while the stored text is still being read, even when forced', ()=>{
  const typing=edit(beginRead('k'),'draft',0);
  expect(nextStep(typing,5000,false)).toBe('none');
  expect(nextStep(typing,5000,true)).toBe('none');
});

test('an unset key loads as an empty note, and a value that is not a string fails the read', ()=>{
  expect(loaded(beginRead('k'),entryOf({value:undefined,version:0}))).toMatchObject({status:'ready',text:''});
  expect(loaded(beginRead('k'),entryOf({value:'saved',version:3}))).toMatchObject({status:'ready',text:'saved',base:{text:'saved',version:3}});
  expect(loaded(beginRead('k'),entryOf({value:42,version:3})).status).toBe('read-failed');
  expect(nextStep(edit(loadFailed(createNotes()),'x',0),5000,true)).toBe('none');
});

test('a read without a version, as an older Claude Code gives, is no empty note but a failed read', ()=>{
  expect(entryOf('saved text')).toBeNull();
  expect(entryOf(undefined)).toBeNull();
});

test('an idle edit is saved only after one second without another edit', ()=>{
  expect(IDLE_MS).toBe(1000);
  const typed=edit(ready(),'a',0);
  expect(nextStep(typed,999,false)).toBe('none');
  expect(nextStep(typed,1000,false)).toBe('save');
});

test('a forced save ignores the idle second, and a text already stored is not written again', ()=>{
  expect(nextStep(edit(ready(),'a',0),0,true)).toBe('save');
  expect(nextStep(edit(ready('a'),'a',0),0,true)).toBe('none');
});

test('the limit counts code points: exactly 32,768 saves, one more is refused and marked too long', ()=>{
  const max='a'.repeat(NOTE_LIMIT-1)+'😀';
  expect([...max].length).toBe(NOTE_LIMIT);
  expect(nextStep(edit(ready(),max,0),1000,false)).toBe('save');
  const over=edit(ready(),max+'a',0);
  expect(nextStep(over,1000,false)).toBe('refuse');
  expect(over.saveError).toBe('too-long');
  expect(edit(over,max,0).saveError).toBeNull();
});

test('a failed write waits five seconds before the next try', ()=>{
  expect(RETRY_MS).toBe(5000);
  const failed=writeFailed(edit(ready(),'a',0),1000);
  expect(failed.saveError).toBe('failed');
  expect(isKept(failed)).toBe(false);
  expect(nextStep(failed,1000+RETRY_MS-1,false)).toBe('none');
  expect(nextStep(failed,1000+RETRY_MS,false)).toBe('save');
  expect(nextStep(failed,1000,true)).toBe('save');
});

test('a write that lands after a newer edit leaves that edit unsaved; one that matches settles it', ()=>{
  expect(isKept(saved(edit(ready(),'ab',500),entry('a',2)))).toBe(false);
  expect(isKept(saved(edit(ready(),'a',0),entry('a',2)))).toBe(true);
});

test('a text another session saved replaces an untouched note, and only an untouched one', ()=>{
  expect(observed(ready('base'),entry('theirs',2))).toMatchObject({text:'theirs',base:{version:2},theirs:null});
  expect(conflict()).toMatchObject({text:'mine',theirs:{text:'theirs',version:2}});
});

test('a version that moved under the same text is no conflict, nor are two sessions that typed the same', ()=>{
  const moved=observed(edit(ready('base'),'mine',0),entry('base',9));
  expect(moved).toMatchObject({text:'mine',base:{version:9},theirs:null});
  expect(nextStep(moved,1000,false)).toBe('save');
  const same=observed(edit(ready('base'),'same',0),entry('same',9));
  expect(same.theirs).toBeNull();
  expect(isKept(same)).toBe(true);
});

test('an open conflict stays open when the other side goes back to the first text', ()=>{
  expect(observed(conflict(),entry('base',3))).toMatchObject({text:'mine',theirs:{text:'base',version:3}});
});

test('during a conflict only the draft is written, and nothing once it holds the text', ()=>{
  const open=conflict();
  expect(nextStep(open,1000,false)).toBe('draft');
  const held=draftSaved(open,{key:'d',text:'mine',version:5});
  expect(nextStep(held,1000,true)).toBe('none');
  expect(nextStep(edit(held,'mine 2',1000),2000,false)).toBe('draft');
});

test('keeping mine writes over the shown text first and drops the draft only after that landed', ()=>{
  const kept=keepMine(draftSaved(conflict(),{key:'d',text:'mine',version:5}));
  expect(kept).toMatchObject({text:'mine',base:{text:'theirs',version:2},theirs:null});
  expect(nextStep(kept,0,true)).toBe('save');
  expect(nextStep(saved(kept,entry('mine',6)),0,true)).toBe('drop');
});

test('taking theirs needs no write but the removal of the draft', ()=>{
  const taken=keepTheirs(draftSaved(conflict(),{key:'d',text:'mine',version:5}));
  expect(taken).toMatchObject({text:'theirs',theirs:null});
  expect(nextStep(taken,0,true)).toBe('drop');
});

test('a waiting draft is raised against the note, and one that says the same is only dropped', ()=>{
  const waiting=loaded(beginRead('k'),entry('main'),[{key:'d1',text:'left',version:2},{key:'d2',text:'main',version:3}]);
  expect(nextStep(waiting,0,false)).toBe('raise');
  const raised=raiseWaiting(waiting);
  expect(raised).toMatchObject({text:'left',theirs:{text:'main'},draft:{key:'d1'}});
  expect(raised.waiting.length).toBe(1);
  const second=raiseWaiting({...waiting,waiting:waiting.waiting.slice(1)});
  expect(second.theirs).toBeNull();
  expect(nextStep(second,0,false)).toBe('drop');
});

test('typing that arrives from an older drawing does not write over the text that replaced it', ()=>{
  const seen=ready('base'), adopted=observed(seen,entry('theirs',2));
  const typed=editSeen(adopted,seen,'base x',0);
  // Its base is the old version, so the save misses and finds the conflict.
  expect(typed).toMatchObject({text:'base x',base:{text:'base',version:1}});
  expect(observed(typed,entry('theirs',2)).theirs).toMatchObject({text:'theirs'});
  // Enter alone says nothing about a text the person had not seen.
  expect(editSeen(adopted,seen,'base',0)).toEqual(adopted);
});

test('typing from an older drawing goes on when only this session typed or saved since', ()=>{
  const seen=ready('base');
  const now=saved(edit(seen,'base x',0),entry('base x',2));
  expect(editSeen(now,seen,'base xy',10)).toMatchObject({text:'base xy',base:{version:2}});
});

test('typing meant for another project\'s note, or for the note before a waiting draft was raised, spoils neither', ()=>{
  const other=loaded(beginRead('other'),entry('elsewhere'));
  expect(editSeen(other,ready('base'),'base x',0)).toEqual(other);
  const waiting=loaded(beginRead('k'),entry('main'),[{key:'d1',text:'left',version:2}]);
  const typed=editSeen(raiseWaiting(waiting),waiting,'main x',0);
  expect(typed).toMatchObject({text:'main x',base:{text:'main'},theirs:null,draft:null});
  expect(typed.waiting.map(d=>d.key)).toEqual(['d1']);
});

test('a side of a conflict is kept even when it is over the limit, but never saved as the note', ()=>{
  const long='a'.repeat(NOTE_LIMIT+1);
  const open=observed(edit(ready('base'),long,0),entry('theirs',2));
  expect(nextStep(open,1000,false)).toBe('draft');
  const held=draftSaved(open,{key:'d',text:long,version:3});
  expect(held.saveError).toBe('too-long');
  expect(nextStep(keepMine(held),0,true)).toBe('refuse');
});

test('a choice counts only for the two texts that were on the drawing it was made on', ()=>{
  const seen=conflict();
  expect(pickSeen(seen,seen,keepTheirs)).toMatchObject({text:'theirs',theirs:null});
  const newer=observed(seen,entry('theirs, newer',3));
  expect(pickSeen(newer,seen,keepMine)).toEqual(newer);
  // The other side is the same note both times, but this session's side is the next waiting draft.
  const first=raiseWaiting(loaded(beginRead('k'),entry('main'),[{key:'d1',text:'first',version:2},{key:'d2',text:'second',version:3}]));
  const second=raiseWaiting({...keepTheirs(first),draft:null});
  expect(second.text).toBe('second');
  expect(pickSeen(second,first,keepTheirs)).toEqual(second);
});

test('the next waiting text is not raised in the same go as a choice', ()=>{
  const waiting=loaded(beginRead('k'),entry('main'),[{key:'d1',text:'first',version:2}]);
  expect(nextStep(waiting,0,true)).toBe('none');
  expect(nextStep(waiting,0,false)).toBe('raise');
});

// After Enter the terminal's field holds either the whole note or only what was typed since (the tail).
for(const [what,tail,value,text,left] of [
  ['more behind the note','','one two!','one two!',null],['more in the middle','','one, two','one, two',null],
  ['the last character removed','','one tw','one tw',null],
  ['typed in the empty field','','abc','one twoabc','abc'],['typed in the empty field, as the note starts','','on','one twoon','on'],
  ['Enter in the empty field','','','one two',''],
] as const) {
  test(`after Enter on "one two", ${what}`, ()=>{ expect(afterEnter({text:'one two',tail},value)).toEqual({text,tail:left}); });
}

test('after Enter, what follows the first character is still told apart', ()=>{
  expect(afterEnter({text:'one twoo',tail:'o'},'on')).toEqual({text:'one twoon',tail:'on'});
  expect(afterEnter({text:'one twoo',tail:'o'},'')).toEqual({text:'one two',tail:''});
  expect(afterEnter({text:'one twoo',tail:'o'},'one twoon')).toEqual({text:'one twoon',tail:null});
});

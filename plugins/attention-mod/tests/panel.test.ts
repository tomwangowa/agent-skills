import {test,expect} from 'claude-code/testing';
import {host,begin,paneTarget,renderedText} from './fixtures.js';
import {GIT_ARGS} from '../hooks/worktree.js';
import {createState,reduceState} from '../hooks/state.js';
import {paneRows,paneLines,inlineFields,footerNotes,sectionById} from '../hooks/view.js';
import {agentsView} from '../hooks/agents.js';
import {THEME_NAMES} from '../hooks/theme.js';

const CWD='/repo/worktrees/feat-x';
const deferred=()=>{ let resolve; const promise=new Promise(r=>{ resolve=r; }); return {promise,resolve}; };
const linked=branch=>({exitCode:0,stdout:`/repo/.git/worktrees/x\n/repo/.git\n${branch}\n`,stderr:''});
const agent=(id,status,description=`task ${id}`)=>({id,type:'Explore',description,status});
// The worktree row lives on page two, so a test that reads it turns there first.
const onPageTwo=async pane=>{ await pane.press({key:'page-2'}); return pane; };

test('a linked worktree shows its path and branch, read with the one allowed git call',async($,on)=>{
  const calls=[];
  const h=host(on,{cwd:()=>CWD,git:e=>{calls.push(e);return linked('feat/x');}});
  await begin($);
  await h.clock.advance(1000);
  // Task 4: the worktree row moved to page two, so this test now turns there first.
  const shown=await renderedText(await onPageTwo(await $.ui.mount(paneTarget())));
  // Page two has no "工作樹" heading any more; the directory row carries the section.
  expect(shown).toContain('工作目錄：');
  expect(shown).toContain(CWD);
  expect(shown).toContain('feat/x');
  expect(calls[0].argv).toEqual(GIT_ARGS);
  expect(calls[0].init).toMatchObject({cwd:CWD,timeoutMs:2000});
});

test('the main checkout shows its directory and branch too',async($,on)=>{
  const h=host(on,{cwd:()=>CWD,git:()=>({exitCode:0,stdout:'/repo/.git\n/repo/.git\nmain\n',stderr:''})});
  await begin($);
  await h.clock.advance(1000);
  const shown=await renderedText(await onPageTwo(await $.ui.mount(paneTarget())));
  expect(shown).toContain(CWD);
  expect(shown).toContain('分支：main');
});

test('a turn that ends in the main loop reads the branch again, a subagent turn does not',async($,on)=>{
  let reads=0;
  const h=host(on,{cwd:()=>CWD,git:()=>{ reads+=1; return linked('feat/x'); }});
  await begin($);
  await h.clock.advance(1000);
  const before=reads;
  await $.turn.complete({turnId:'turn-one',answer:'done'});
  await h.clock.advance(1000);
  expect(reads).toBe(before+1);
  await $.turn.complete({turnId:'turn-two',answer:'done',agentId:'sub-one'});
  await h.clock.advance(1000);
  expect(reads).toBe(before+1);
});

test('a git read that throws keeps the path and marks the branch unreadable',async($,on)=>{
  const h=host(on,{cwd:()=>CWD,git:async()=>{ throw new Error('spawn failed'); }});
  await begin($);
  await h.clock.advance(1000);
  const shown=await renderedText(await onPageTwo(await $.ui.mount(paneTarget())));
  expect(shown).toContain(CWD);
  expect(shown).toContain('無法讀取');
});

test('a directory change shows the waiting label while the new read is open, never the old branch',async($,on)=>{
  let here=CWD;
  const held=deferred();
  const h=host(on,{cwd:()=>here,git:()=>here===CWD ? linked('feat/x') : held.promise});
  await begin($);
  await h.clock.advance(1000);
  here='/repo/worktrees/y';
  await h.clock.advance(1000);
  const shown=await renderedText(await onPageTwo(await $.ui.mount(paneTarget())));
  expect(shown).toContain('分支：讀取中');
  expect(shown).toContain('/repo/worktrees/y');
  expect(shown).not.toContain('feat/x');
});

test('a detached HEAD shows the detached label',async($,on)=>{
  const h=host(on,{cwd:()=>CWD,git:()=>({exitCode:0,stdout:'/repo/.git/worktrees/x\n/repo/.git\nHEAD\n',stderr:''})});
  await begin($);
  await h.clock.advance(1000);
  expect(await renderedText(await onPageTwo(await $.ui.mount(paneTarget())))).toContain('分離 HEAD');
});

test('a read that finishes after a session reset is dropped, and its branch never shows',async($,on)=>{
  const first=deferred();
  const second=deferred();
  let reads=0;
  const h=host(on,{cwd:()=>CWD,git:()=>{ reads+=1; return reads===1 ? first.promise : second.promise; }});
  await begin($);
  const pane=await onPageTwo(await $.ui.mount(paneTarget()));
  await $.session.end({reason:'clear',sessionId:'session-one',resume:{}});
  h.setSession('session-two');
  await h.clock.advance(1000);
  first.resolve(linked('old/x'));
  await h.clock.advance(1000);
  // The bound session's read is still pending, so the old branch must not be on screen yet.
  expect(reads).toBe(2);
  expect(await renderedText(pane)).not.toContain('old/x');
  second.resolve(linked('new/y'));
  await h.clock.advance(1000);
  expect(await renderedText(pane)).toContain('new/y');
  expect(await renderedText(pane)).not.toContain('old/x');
});

test('a directory change in the middle of a turn brings the new branch without waiting for the turn to end',async($,on)=>{
  let here='/repo/docs', branch='main', reads=0;
  const h=host(on,{cwd:()=>here,git:()=>{ reads+=1; return linked(branch); }});
  await begin($);
  await $.turn.start({text:'go',turnId:'turn-one'});
  await h.clock.advance(1000);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'toggle-collapse'});
  expect(await renderedText(pane)).toContain('docs | main');
  const before=reads;
  here='/repo'; branch='feat/y';
  await h.clock.advance(2000);
  expect(await renderedText(pane)).toContain('repo | feat/y');
  // One read per directory change, not one per tick.
  await h.clock.advance(5000);
  expect(reads).toBe(before+1);
});

test('a read of a directory the session has already left does not take the branch off the row',async($,on)=>{
  const held=deferred();
  let here='/repo', reads=0;
  const h=host(on,{cwd:()=>here,git:()=>{ reads+=1; return here==='/repo' ? linked('main') : held.promise; }});
  await begin($);
  await h.clock.advance(1000);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'toggle-collapse'});
  here='/repo/docs';
  await h.clock.advance(1000);
  expect(reads).toBe(2);
  here='/repo';
  await h.clock.advance(1000);
  held.resolve(linked('main'));
  await h.clock.settle();
  expect(await renderedText(pane)).toContain('repo | main');
  // The earlier read of this directory still stands, so nothing is read again.
  await h.clock.advance(3000);
  expect(reads).toBe(2);
});

test('a directory left for a third one during its read is skipped, and the third one is read',async($,on)=>{
  const held=deferred();
  let here='/repo';
  // Each directory is its own repository, so a read that is not skipped also shows as a switch to that one's note.
  const inRepo=(dir,branch)=>({exitCode:0,stdout:`${dir}/.git\n${dir}/.git\n${branch}\n`,stderr:''});
  const h=host(on,{cwd:()=>here,git:()=>here==='/repo' ? inRepo('/repo','main') : here==='/b' ? held.promise : inRepo('/c','feat/c'),store:()=>undefined});
  await begin($);
  await h.clock.advance(1000);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'toggle-collapse'});
  here='/b';
  await h.clock.advance(1000);
  here='/c';
  await h.clock.advance(1000);
  held.resolve(inRepo('/b','feat/b'));
  await h.clock.advance(2000);
  expect(await renderedText(pane)).toContain('c | feat/c');
  expect(h.record.stored).toEqual(['notes:/repo/.git','notes:/c/.git']);
});

test('a turn that ends while a directory change is being read reads again, so a branch switched meanwhile shows',async($,on)=>{
  const held=deferred();
  let here='/repo/docs', branch='main', reads=0;
  const h=host(on,{cwd:()=>here,git:()=>{ reads+=1; return reads===2 ? held.promise : linked(branch); }});
  await begin($);
  await h.clock.advance(1000);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'toggle-collapse'});
  here='/repo';
  await h.clock.advance(1000);
  expect(reads).toBe(2);
  branch='feat/y';
  await $.turn.complete({turnId:'turn-one',answer:'done'});
  held.resolve(linked('main'));
  await h.clock.settle();
  expect(reads).toBe(3);
  expect(await renderedText(pane)).toContain('repo | feat/y');
});

test('a directory change read that lands after /clear is dropped',async($,on)=>{
  const old=deferred(), fresh=deferred();
  let here='/repo/docs', reads=0;
  const h=host(on,{cwd:()=>here,git:()=>{ reads+=1; return reads===1 ? linked('main') : reads===2 ? old.promise : fresh.promise; }});
  await begin($);
  await h.clock.advance(1000);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'toggle-collapse'});
  here='/repo';
  await h.clock.advance(1000);
  expect(reads).toBe(2);
  await $.session.end({reason:'clear',sessionId:'session-one',resume:{}});
  h.setSession('session-two');
  await h.clock.advance(1000);
  old.resolve(linked('old/x'));
  await h.clock.advance(1000);
  expect(await renderedText(pane)).not.toContain('old/x');
  fresh.resolve(linked('new/y'));
  await h.clock.advance(1000);
  expect(await renderedText(pane)).toContain('repo | new/y');
});

test('a turn that starts while a read is in flight reads again once it lands, so the new directory is not left waiting',async($,on)=>{
  const first=deferred();
  let here=CWD;
  let reads=0;
  const h=host(on,{cwd:()=>here,git:()=>{ reads+=1; return reads===1 ? first.promise : linked('feat/y'); }});
  await begin($);
  const pane=await onPageTwo(await $.ui.mount(paneTarget()));
  await h.clock.advance(1000);
  // The first read started in the old directory and is still pending when the next turn begins after a cd.
  await $.turn.start({text:'turn two',turnId:'turn-two'});
  here='/repo/worktrees/y';
  expect(reads).toBe(1);
  first.resolve(linked('feat/x'));
  await h.clock.advance(1000);
  expect(reads).toBe(2);
  expect(await renderedText(pane)).toContain('feat/y');
  expect(await renderedText(pane)).not.toContain('分支：讀取中');
});

test('a git read that never answers blocks no turn, and only one read is in flight',async($,on)=>{
  const never=deferred();
  let reads=0;
  host(on,{cwd:()=>CWD,git:()=>{ reads+=1; return never.promise; }});
  await begin($);
  await $.turn.start({text:'first turn',turnId:'turn-one'});
  await $.turn.start({text:'second turn',turnId:'turn-two'});
  expect(reads).toBe(1);
  never.resolve({exitCode:128,stdout:'',stderr:''});
});

test('the subagent section collapses to a count of running and waiting subagents',async($,on)=>{
  const h=host(on,{cwd:()=>CWD,agents:()=>[agent('r1','running','find routes'),agent('r2','running'),agent('w1','waiting'),agent('p1','pending'),agent('c1','completed'),agent('c2','completed')]});
  await begin($);
  await h.clock.advance(1000);
  const shown=await renderedText(await $.ui.mount(paneTarget()));
  expect(shown).toContain('子代理：3 個執行中');
  expect(shown).not.toContain('find routes');
});

test('when the subagent list fails, the section says unreadable instead of keeping the last count',async($,on)=>{
  let fail=false;
  const h=host(on,{cwd:()=>CWD,agents:async()=>{ if(fail) throw new Error('boom'); return [agent('r1','running')]; }});
  await begin($);
  const pane=await $.ui.mount(paneTarget());
  await h.clock.advance(1000);
  expect(await renderedText(pane)).toContain('子代理：1 個執行中');
  fail=true;
  await h.clock.advance(1000);
  const shown=await renderedText(pane);
  expect(shown).toContain('子代理：無法讀取');
  expect(shown).not.toContain('1 個執行中');
});

test('a subagent that never answers turns the section unreadable after two seconds, not stale',async($,on)=>{
  const never=deferred();
  const h=host(on,{cwd:()=>CWD,agents:()=>never.promise});
  await begin($);
  const pane=await $.ui.mount(paneTarget());
  await h.clock.advance(1000);
  expect(await renderedText(pane)).not.toContain('子代理');
  await h.clock.advance(2000);
  expect(await renderedText(pane)).toContain('子代理：無法讀取');
  never.resolve([]);
});

test('a subagent tool call leaves the action row alone',async($,on)=>{
  const never=deferred();
  const h=host(on,{tool:e=>e.agentId ? never.promise : {result:'fixture-output'}});
  await begin($);
  await $.turn.start({text:'task',turnId:'turn-one'});
  const call=$.tool.call({tool:'Read',file_path:'/repo/a.ts',tool_use_id:'sub-read',agentId:'sub-1'});
  await h.clock.advance(1000);
  const shown=await renderedText(await $.ui.mount(paneTarget()));
  expect(shown).toContain('本回合進行中，尚無執行中工具');
  expect(shown).not.toContain('正在執行');
  never.resolve({result:'fixture-output'});
  await call;
});

test('outside git the directory is still shown, and the subagent row stays hidden without an answer',async($,on)=>{
  const h=host(on);
  await begin($);
  await h.clock.advance(1000);
  const pane=await $.ui.mount(paneTarget());
  expect(await renderedText(pane)).not.toContain('子代理');
  await pane.press({key:'page-2'});
  expect(await renderedText(pane)).toContain('不是 git 資料夾');
});

/** The key of every Button in a drawn pane, in tree order. */
const buttonKeys=async pane=>{
  const keys=[];
  const walk=node=>{ if(node && typeof node==='object'){ if(node.type==='Button') keys.push(node.props?.key); (node.children??[]).forEach(walk); } };
  walk(await pane.drawn());
  return keys;
};

test('the dock subagent button expands the rows, keeps the choice across ticks, and lists the newest five ended',async($,on)=>{
  const ended=[1,2,3,4,5,6,7].map(n=>agent(`c${n}`,'completed',`done ${n}`));
  const h=host(on,{cwd:()=>CWD,agents:()=>[agent('r1','running','find routes'),...ended]});
  await begin($);
  const pane=await $.ui.mount(paneTarget());
  await h.clock.advance(1000);
  expect(await buttonKeys(pane)).toContain('toggle-agents');
  expect(await renderedText(pane)).toContain('展開子代理');
  expect(await renderedText(pane)).not.toContain('find routes');
  await pane.press({key:'toggle-agents'});
  await h.clock.advance(1000);
  const shown=await renderedText(pane);
  expect(shown).toContain('收起子代理');
  expect(shown).toContain('find routes（running）');
  expect(shown).toContain('done 7（completed）');
  expect(shown).toContain('done 3（completed）');
  expect(shown).not.toContain('done 2（completed）');
});

/** The visible text of a node, flattened the way a reader sees it. */
const visibleText=node=>typeof node==='string' ? node : (node?.children ?? []).map(visibleText).join('');
/** Every Text node in a drawn pane whose visible text contains the needle. */
const textNodesWith=async(pane,needle)=>{
  const found=[];
  const walk=node=>{ if(node && typeof node==='object'){ if(node.type==='Text' && visibleText(node).includes(needle)) found.push(node); (node.children??[]).forEach(walk); } };
  walk(await pane.drawn());
  return found;
};
test('a long path with CJK characters and spaces is drawn as a wrapping row, with its branch whole',async($,on)=>{
  const path='/repo/工作 樹/'+'資料夾 '.repeat(6)+'feat-x';
  const h=host(on,{cwd:()=>path,git:()=>linked('feat/x')});
  await begin($);
  await h.clock.advance(1000);
  const pane=await onPageTwo(await $.ui.mount(paneTarget()));
  const rows=await textNodesWith(pane,path);
  expect(rows.length).toBeGreaterThan(0);
  expect(rows.every(node=>node.props?.wrap==='wrap')).toBe(true);
  expect(await renderedText(pane)).toContain(path);
  expect(await renderedText(pane)).toContain('feat/x');
});

// The inline pane is declared with rows:18 in register.js (ui.open); the need-you line must land inside that height.
const INLINE_ROWS=18;
test('worst inline case: a 120-character path, three inputs and five subagents keep the need-you line above the inputs',()=>{
  let s=createState('s');
  for(const [id,at] of [['a',0],['b',60000],['c',120000]]) s=reduceState(s,{type:'external-input',entry:{id,kind:'hook 注入',origin:'引擎',excerpt:`text-${id}`},sessionId:'s',epoch:s.epoch,at});
  s=reduceState(s,{type:'wait-start',kind:'question',id:'q',at:130000});
  const path='/repo/'+'a'.repeat(114);
  expect(path.length).toBe(120);
  const agents=agentsView({list:[1,2,3,4,5].map(n=>agent(`r${n}`,'running'))},0,new Map());
  const extras={worktree:{path,branch:'feat/x'},agents};
  const view=paneRows(s,0,extras);
  const lines=paneLines(s,0,extras);
  const lineAt=prefix=>lines.findIndex(l=>l.startsWith(prefix));
  expect(inlineFields(view).map(f=>f.label)).toEqual(['目標','脈絡','動作','證據','需要你','工作樹','子代理']);
  expect(lineAt('需要你：')).toBeGreaterThan(lineAt('動作：'));
  expect(lineAt('需要你：')).toBeLessThan(lineAt('外部輸入：'));
  expect(lineAt('需要你：')).toBeLessThan(INLINE_ROWS);
  // Title, blank, one line per field, the inputs label with its rows and gap note, a blank, then the footer.
  const inputs=sectionById(view,'inputs');
  const inputLines=1+inputs.rows.reduce((n,r)=>n+(r.excerpt ? 2 : 1),0)+inputs.notes.length;
  expect(lines.length).toBe(2+inlineFields(view).length+inputLines+1+footerNotes(view).length);
});

test('the inline layout shows the subagent count without the button',async($,on)=>{
  const h=host(on,{cwd:()=>CWD,agents:()=>[agent('r1','running')]});
  await begin($);
  await h.clock.advance(1000);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  expect(await buttonKeys(pane)).not.toContain('toggle-agents');
  expect(await renderedText(pane)).toContain('子代理：1 個執行中');
});

/** Every node of one type in a drawn pane, in tree order. */
const nodesOf=async(pane,type)=>{
  const found=[];
  const walk=node=>{ if(node && typeof node==='object'){ if(node.type===type) found.push(node); (node.children??[]).forEach(walk); } };
  walk(await pane.drawn());
  return found;
};

test('the panel opens on page one, where the summary is, with neither the worktree row nor the feedback form',async($,on)=>{
  const h=host(on,{cwd:()=>CWD,git:()=>linked('feat/x')});
  await begin($);
  await h.clock.advance(1000);
  const shown=await renderedText(await $.ui.mount(paneTarget('terminal','inline')));
  expect(shown).toContain('摘要');
  expect(shown).not.toContain('工作樹');
  expect(shown).not.toContain('回饋');
});

test('the command argument picks the page: 2 turns to the worktree page, 9 changes nothing',async($,on)=>{
  const h=host(on,{cwd:()=>CWD,git:()=>linked('feat/x')});
  await begin($);
  await h.clock.advance(1000);
  await $.command.run({command:'attention',args:'9',origin:{kind:'composer'}});
  const first=await $.ui.mount(paneTarget('terminal','inline'));
  expect(await renderedText(first)).toContain('摘要');
  await first.unmount();
  await $.command.run({command:'attention',args:'2',origin:{kind:'composer'}});
  const shown=await renderedText(await $.ui.mount(paneTarget('terminal','inline')));
  expect(shown).toContain('工作目錄：');
  expect(shown).not.toContain('摘要');
});

test('the command description names the page argument',async($,on)=>{
  const h=host(on);
  await begin($);
  expect(h.record.commands[0].description).toBe('開啟目前工作脈絡面板；/attention 1–4 切頁');
});

test('four tabs carry the digit hotkeys in order, and the current page is marked with a dot',async($,on)=>{
  host(on);
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  const tabs=async()=>(await nodesOf(pane,'Button')).filter(b=>b.props.hotkey).map(b=>b.props);
  expect((await tabs()).map(p=>p.hotkey)).toEqual(['1','2','3','4']);
  expect((await tabs()).map(p=>p.label)).toEqual(['● 即時','更多','Theme','Notes']);
  await pane.press({key:'page-2'});
  expect((await tabs()).map(p=>p.label)).toEqual(['即時','● 更多','Theme','Notes']);
});

// The three groups on page two are told apart by their row labels, so the headings are gone.
const PAGE_TWO_GROUPS=['工作樹','模型','權限','用量','額度與載入'];
const headingsOf=async pane=>{
  const found=[];
  const walk=node=>{
    if(node && typeof node==='object'){
      const kids=Array.isArray(node.children)?node.children:[node.children];
      if(node.type==='Text' && kids.length===1 && PAGE_TWO_GROUPS.includes(kids[0])) found.push(kids[0]);
      kids.forEach(walk);
    }
  };
  walk(await pane.drawn());
  return found;
};

test('page two draws its groups without headings, and each row keeps its own label',async($,on)=>{
  const h=host(on,{cwd:()=>CWD,git:()=>linked('feat/x')});
  await begin($);
  await h.clock.advance(1000);
  const pane=await onPageTwo(await $.ui.mount(paneTarget('terminal','inline')));
  expect(await headingsOf(pane)).toEqual([]);
  const shown=await renderedText(pane);
  for(const label of ['工作目錄：','分支：','模型：','已載入 skill：']) expect(shown).toContain(label);
});

test('dock page two draws its five bordered groups without headings',async($,on)=>{
  const h=host(on,{cwd:()=>CWD,git:()=>linked('feat/x')});
  await begin($);
  await h.clock.advance(1000);
  const pane=await onPageTwo(await $.ui.mount(paneTarget('terminal','dock')));
  expect(await headingsOf(pane)).toEqual([]);
  const borders=[];
  const walk=node=>{ if(node && typeof node==='object'){ if(node.props?.borderStyle) borders.push(node.props.borderStyle); (node.children??[]).forEach(walk); } };
  walk(await pane.drawn());
  expect(borders).toEqual(['round','round','round','round','round']);
  expect(await renderedText(pane)).toContain('工作目錄：');
});

test('the feedback form is on page two only, and its input takes no automatic focus',async($,on)=>{
  host(on);
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  expect(await renderedText(pane)).not.toContain('回饋');
  await pane.press({key:'page-2'});
  expect(await renderedText(pane)).toContain('回饋');
  await pane.press({key:'open-feedback'});
  const [input]=await nodesOf(pane,'Input');
  expect(input.props.key).toBe('attention-feedback');
  expect(input.props.autoFocus).toBeUndefined();
});

test('the page survives a session clear, as the fold does',async($,on)=>{
  host(on);
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'page-2'});
  await $.session.end({reason:'clear',sessionId:'session-one',resume:{}});
  const labels=(await nodesOf(pane,'Button')).filter(b=>b.props.hotkey).map(b=>b.props.label);
  expect(labels).toEqual(['即時','● 更多','Theme','Notes']);
});

const usageOf=(input,output,read,write)=>({input_tokens:input,output_tokens:output,cache_read_input_tokens:read,cache_creation_input_tokens:write,model:'m'});
const oneStep=async($,agentId)=>{
  const step=$.turn.step({turnId:'turn-one',index:0,model:'haiku',messageCount:1,...(agentId?{agentId}:{})});
  for await (const chunk of step) void chunk;
  return step.result;
};
const clear=async($,h)=>{
  await $.session.end({reason:'clear',sessionId:'session-one',resume:{}});
  h.setSession('session-two');
  await h.clock.advance(1000);
};

test('page two shows the mode with the Shift+Tab hint, and the setting help only when opened',async($,on)=>{
  const h=host(on,{mode:'plan'});
  await begin($);
  await h.clock.advance(1000);
  for(const placement of ['inline','dock']){
    const pane=await onPageTwo(await $.ui.mount(paneTarget('terminal',placement)));
    let shown=await renderedText(pane);
    expect(shown).toContain('權限模式：plan');
    expect(shown).toContain('Shift+Tab 切換');
    expect(shown).not.toContain('permissions.defaultMode');
    await pane.press({key:'toggle-permissionHelp'});
    shown=await renderedText(pane);
    expect(shown).toContain('permissions.defaultMode');
    expect(shown).toContain('--permission-mode');
    await pane.press({key:'toggle-permissionHelp'});
    await pane.press({key:'page-1'});
    await pane.unmount();
  }
});

test('a failed mode read says unknown and leaves the other rows',async($,on)=>{
  const h=host(on,{mode:()=>{ throw new Error('state read failed'); }});
  await begin($);
  await h.clock.advance(5000);
  const shown=await renderedText(await onPageTwo(await $.ui.mount(paneTarget())));
  expect(shown).toContain('權限模式：未知');
  expect(shown).toContain('claude-haiku-5-5');
});

test('tokens add up across the main loop and subagents, and reset on clear',async($,on)=>{
  const h=host(on,{step:()=>usageOf(1000,20,30000,400)});
  await begin($);
  await oneStep($);
  await oneStep($,'sub-one');
  const pane=await onPageTwo(await $.ui.mount(paneTarget()));
  expect(await renderedText(pane)).toContain('輸入 2k、輸出 40、快取讀 60k、快取寫 800');
  expect(await renderedText(pane)).toContain('面板載入、/clear 或 /resume 起累計');
  await clear($,h);
  expect(await renderedText(pane)).toContain('輸入 0、輸出 0、快取讀 0、快取寫 0');
});

test('a step that lands after a session reset is not counted',async($,on)=>{
  const held=deferred(), entered=deferred();
  const h=host(on,{step:async()=>{ entered.resolve(); await held.promise; return usageOf(5,5,5,5); }});
  await begin($);
  const step=oneStep($);
  // The panel's hook has read the starting session once the request reaches the bottom of the chain.
  await entered.promise;
  await clear($,h);
  held.resolve();
  await step;
  expect(await renderedText(await onPageTwo(await $.ui.mount(paneTarget())))).toContain('輸入 0、輸出 0');
});

test('the first step after /clear is counted even before the new id is bound',async($,on)=>{
  const held=deferred(), entered=deferred();
  const h=host(on,{step:async()=>{ entered.resolve(); await held.promise; return usageOf(5,6,7,8); }});
  await begin($);
  await $.session.end({reason:'clear',sessionId:'session-one',resume:{}});
  const step=oneStep($);
  await entered.promise;
  h.setSession('session-two');
  await h.clock.advance(1000);
  held.resolve();
  await step;
  expect(await renderedText(await onPageTwo(await $.ui.mount(paneTarget())))).toContain('輸入 5、輸出 6、快取讀 7、快取寫 8');
});

test('an unreadable directory says unknown instead of dropping the section',async($,on)=>{
  const h=host(on,{cwd:()=>{ throw new Error('cwd read failed'); }});
  await begin($);
  await h.clock.advance(1000);
  const shown=await renderedText(await onPageTwo(await $.ui.mount(paneTarget())));
  expect(shown).toContain('工作目錄：未知');
  expect(shown).toContain('分支：未知');
});

test('context and cost come from session.usage',async($,on)=>{
  const h=host(on,{usage:{startedAt:0,context:{percent:12,tokens:24000,window:200000},rateLimits:[],cost:{usd:1.234}}});
  await begin($);
  await h.clock.advance(5000);
  const shown=await renderedText(await onPageTwo(await $.ui.mount(paneTarget())));
  expect(shown).toContain('Context：12%（24k / 200k）');
  expect(shown).toContain('花費：$1.23');
});

test('the folded row and page two measure context against the compaction window',async($,on)=>{
  const h=host(on,{usage:{startedAt:0,context:{percent:18,tokens:184000,window:1000000,breakdown:{rawMaxTokens:400000}},rateLimits:[]}});
  await begin($);
  await h.clock.advance(5000);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'toggle-collapse'});
  expect(await renderedText(pane)).toContain('ctx 46%');
  await pane.press({key:'toggle-collapse'});
  expect(await renderedText(await onPageTwo(pane))).toContain('Context：46%（184k / 400k）');
});

test('the folded row uses the short model name, page two the full one, and a name read for another model is not shown',async($,on)=>{
  let model='claude-opus-5-6', named={model:'claude-opus-5-6',modelLabel:'Opus 5.6'}, fail=false;
  const h=host(on,{sessionModel:()=>model,usage:()=>{ if(fail) throw new Error('usage read failed'); return {startedAt:0,context:{window:1000000,breakdown:named},rateLimits:[]}; }});
  await begin($);
  await h.clock.advance(5000);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'toggle-collapse'});
  expect(await renderedText(pane)).toContain('Opus 5.6');
  expect(await renderedText(pane)).not.toContain('claude-opus-5-6');
  fail=true;
  await h.clock.advance(5000);
  expect(await renderedText(pane)).toContain('Opus 5.6');
  expect(await renderedText(pane)).not.toContain('claude-opus-5-6');
  fail=false;
  model='claude-haiku-5-5';
  await h.clock.advance(5000);
  expect(await renderedText(pane)).toContain('claude-haiku-5-5');
  expect(await renderedText(pane)).not.toContain('Opus');
  named={model:'claude-haiku-5-5',modelLabel:'Haiku 5.5'};
  await h.clock.advance(5000);
  expect(await renderedText(pane)).toContain('Haiku 5.5');
  await pane.press({key:'toggle-collapse'});
  expect(await renderedText(await onPageTwo(pane))).toContain('模型：claude-haiku-5-5');
});

test('a slow model read does not undo the tokens counted while it was open',async($,on)=>{
  const held=deferred();
  const h=host(on,{sessionModel:async()=>{ await held.promise; return 'claude-slow'; },step:()=>usageOf(9,9,9,9)});
  await begin($);
  await h.clock.advance(5000);
  await oneStep($);
  held.resolve();
  await h.clock.advance(1000);
  const shown=await renderedText(await onPageTwo(await $.ui.mount(paneTarget())));
  expect(shown).toContain('claude-slow');
  expect(shown).toContain('輸入 9、輸出 9');
});

const statusTarget=(text,maxRows=5)=>({plugin:'attention-mod',surface:'terminal',component:'StatusLine',requestId:'status',props:{text,isManaged:false,isWorking:false,maxRows,columns:120}});
/** A started panel whose values are all read, then folded in the dock. */
const parkedPanel=async($,on,options={})=>{
  const h=host(on,{cwd:()=>CWD,git:()=>linked('feat/x'),...options});
  await begin($);
  await h.clock.advance(5000);
  const pane=await $.ui.mount(paneTarget());
  await pane.press({key:'toggle-collapse'});
  return {h,pane};
};
const plain=text=>text.replace(/\u001b\[[0-9;]*m/g,'');

test('parked: the row is appended under the line the person already has',async($,on)=>{
  const {h}=await parkedPanel($,on);
  await $.ui.mount(statusTarget('mine \u001b[32mgreen\n\n'));
  const drawn=h.record.statusLines.at(-1);
  expect(drawn.startsWith('mine \u001b[32mgreen\n\u001b[0m')).toBe(true);
  expect(drawn.split('\n').length).toBe(2);
  expect(plain(drawn.split('\n')[1])).toBe('claude-haiku-5-5 | feat-x | feat/x | /attention 打開面板');
  expect(drawn).toContain('\u001b[36mclaude-haiku-5-5\u001b[0m');
});

test('parked with no status line: the row stands alone',async($,on)=>{
  const {h}=await parkedPanel($,on);
  await $.ui.mount(statusTarget(null));
  expect(h.record.statusLines.at(-1).split('\n').length).toBe(1);
  expect(plain(h.record.statusLines.at(-1))).toContain('/attention 打開面板');
});

test('not parked: the status line is untouched',async($,on)=>{
  const h=host(on);
  await begin($);
  await $.ui.mount(statusTarget('mine'));
  await $.ui.mount({...statusTarget(null),requestId:'status-two'});
  // The kit may draw a site more than once; whatever it drew must be what the engine was given.
  expect([...new Set(h.record.statusLines)]).toEqual(['mine',null]);
});

test('parked and never asked for a status line: plain text is pinned after two ticks',async($,on)=>{
  const {h}=await parkedPanel($,on);
  await h.clock.advance(1000);
  expect(h.record.statuses).toEqual([]);
  await h.clock.advance(1000);
  expect(h.record.statuses.at(-1)).toBe('claude-haiku-5-5 | feat-x | feat/x | /attention 打開面板');
});

test('no room: the two-line status stays as it was and plain text is pinned',async($,on)=>{
  const {h}=await parkedPanel($,on);
  await $.ui.mount(statusTarget('a\nb',2));
  await h.clock.advance(2000);
  expect(h.record.statusLines.at(-1)).toBe('a\nb');
  expect(h.record.statuses.at(-1)).toContain('/attention 打開面板');
});

test('the coloured row and the pinned text are never both on screen',async($,on)=>{
  const {h}=await parkedPanel($,on);
  await h.clock.advance(2000);
  expect(h.record.statuses.at(-1)).toContain('/attention');
  const status=await $.ui.mount(statusTarget('mine'));
  await h.clock.advance(1000);
  await status.drawn();
  expect(h.record.statuses.at(-1)).toBeUndefined();
  await h.clock.advance(3000);
  await status.drawn();
  expect(h.record.statuses.at(-1)).toBeUndefined();
});

test('/attention leaves neither the row nor the pinned text behind',async($,on)=>{
  const {h}=await parkedPanel($,on);
  const status=await $.ui.mount(statusTarget('mine'));
  await status.unmount();
  await h.clock.advance(3000);
  expect(h.record.statuses.at(-1)).toContain('/attention');
  await $.command.run({command:'attention',args:'',origin:{kind:'composer'}});
  expect(h.record.statuses.at(-1)).toBeUndefined();
  await $.ui.mount({...statusTarget('mine'),requestId:'status-two'});
  expect(h.record.statusLines.at(-1)).toBe('mine');
});

test('folding reads the session values at once instead of waiting for the fifth tick',async($,on)=>{
  const h=host(on,{cwd:()=>CWD});
  await begin($);
  await h.clock.advance(1000);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'toggle-collapse'});
  await h.clock.advance(1000);
  expect(await renderedText(pane)).toContain('claude-haiku-5-5');
});

test('inline collapsed draws the coloured fields without the hint',async($,on)=>{
  const h=host(on,{cwd:()=>CWD,git:()=>linked('feat/x'),usage:{startedAt:0,context:{percent:85,tokens:1,window:2},rateLimits:[]}});
  await begin($);
  await h.clock.advance(5000);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'toggle-collapse'});
  const colours={};
  const walk=node=>{ if(node && typeof node==='object'){ const kids=node.children??[]; if(node.type==='Text' && kids.length===1 && typeof kids[0]==='string') colours[kids[0]]=node.props?.color; kids.forEach(walk); } };
  walk(await pane.drawn());
  expect(colours['claude-haiku-5-5']).toBe('cyan');
  expect(colours['feat/x']).toBe('magenta');
  expect(colours['ctx 85%']).toBe('red');
  expect(await renderedText(pane)).not.toContain('/attention');
});

test('the pinned text is cleared the moment the row is drawn, not on the next tick',async($,on)=>{
  const {h}=await parkedPanel($,on);
  await h.clock.advance(2000);
  expect(h.record.statuses.at(-1)).toContain('/attention');
  await $.ui.mount(statusTarget('mine'));
  expect(h.record.statuses.at(-1)).toBeUndefined();
});

test('a usage that cannot be read does not stop the rest of the step observation',async($,on)=>{
  // Adding a BigInt to a number throws, so this usage makes the token count fail inside the hook.
  host(on,{step:()=>({input_tokens:1n})});
  await begin($);
  const step=$.turn.step({turnId:'turn-one',index:0,model:'haiku',messageCount:1,effort:'high'});
  for await (const chunk of step) void chunk;
  await step.result;
  expect(await renderedText(await onPageTwo(await $.ui.mount(paneTarget())))).toContain('努力程度：high');
});

test('the pinned text is cleared once more on the next tick, in case the clear made while drawing was ignored',async($,on)=>{
  const {h}=await parkedPanel($,on);
  await h.clock.advance(2000);
  const clears=()=>h.record.statuses.filter(text=>text===undefined).length;
  expect(clears()).toBe(0);
  const status=await $.ui.mount(statusTarget('mine'));
  expect(clears()).toBe(1);
  await h.clock.advance(1000);
  await status.drawn();
  expect(clears()).toBe(2);
  await h.clock.advance(1000);
  await status.drawn();
  expect(clears()).toBe(2);
});

test('the folded row carries quota left, and the cost when there is no quota',async($,on)=>{
  let rateLimits=[{kind:'five_hour',percentUsed:3},{kind:'seven_day',percentUsed:10}];
  const h=host(on,{usage:()=>({startedAt:0,context:{percent:12,tokens:1,window:2},rateLimits,cost:{usd:5.849}})});
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'toggle-collapse'});
  await h.clock.advance(5000);
  expect(await renderedText(pane)).toContain('ctx 12% | 5h left 97% | 7d left 90%');
  rateLimits=[];
  await h.clock.advance(5000);
  expect(await renderedText(pane)).toContain('ctx 12% | ~$5.85');
});

const WARM={darkTheme:'暖流'};
const claudeTheme=name=>()=>[{key:'theme',value:name}];
const treeOf=node=>node && typeof node==='object' ? [node,...(node.children??[]).flatMap(treeOf)] : [];
const ownText=node=>(node.children??[]).map(kid=>typeof kid==='string' ? kid : ownText(kid)).join('');
/** Border colours of the dock's sections, by section heading. */
const borders=async pane=>Object.fromEntries(treeOf(await pane.drawn()).filter(n=>n.type==='Box' && n.props?.borderStyle).map(n=>[ownText(treeOf(n).find(k=>k.type==='Text')),n.props.borderColor]));
const textNode=async (pane,text)=>treeOf(await pane.drawn()).filter(n=>n.type==='Text' && ownText(n).includes(text)).at(-1);

test('a warm dark theme recolours the dock and keeps yellow for a pending wait',{options:WARM},async($,on)=>{
  const held=deferred();
  const h=host(on,{configRows:claudeTheme('dark-ansi'),tool:()=>held.promise});
  await begin($);
  const pane=await $.ui.mount(paneTarget());
  expect(await borders(pane)).toMatchObject({'摘要':'#ff8c00','外部輸入':'#ffffff'});
  const call=$.tool.call({tool:'AskUserQuestion',questions:[],tool_use_id:'ask-one'});
  await h.clock.advance(1000);
  await $.ui.mount({plugin:'attention-mod',surface:'terminal',component:'AskUserQuestion',requestId:'ask-one',props:{questions:[]}});
  await h.clock.advance(1000);
  expect((await borders(pane))['即時']).toBe('yellow');
  held.resolve({result:'answered'});
  await call;
});

const PAGE_TWO=['工作目錄：','模型：','權限模式：','Context：','額度：'];
for(const [name,options,accent] of [['the default theme',{},'cyan'],['a warm theme',WARM,'#ff8c00']]) test(`page two takes its frames, and nothing else, from ${name}`,{options},async($,on)=>{
  host(on,{configRows:claudeTheme('dark-ansi')});
  await begin($);
  const dock=await onPageTwo(await $.ui.mount(paneTarget()));
  expect(Object.values(await borders(dock))).toEqual(PAGE_TWO.map(()=>accent));
  // Labels in the accent were hard to read on the dock's grey, so the text keeps the terminal's own colour.
  const colours=async pane=>treeOf(await pane.drawn()).filter(n=>n.type==='Text').map(n=>n.props?.color).filter(Boolean);
  for(const label of PAGE_TWO) expect((await textNode(dock,label)).props).toMatchObject({bold:true});
  expect(await colours(dock)).toEqual([]);
  await dock.unmount();
  expect(await colours(await $.ui.mount(paneTarget('terminal','inline')))).toEqual([]);
});

test('a light Claude Code theme uses the light setting, which is still the default theme',{options:WARM},async($,on)=>{
  host(on,{configRows:claudeTheme('light')});
  await begin($);
  expect((await borders(await $.ui.mount(paneTarget())))['摘要']).toBe('cyan');
});

test('a light terminal under a dark Claude Code theme: dark shades in the dock, light ones outside it',{options:{background:'淺色',lightTheme:'暖流'}},async($,on)=>{
  const h=host(on,{configRows:claudeTheme('dark-ansi')});
  await begin($);
  await h.clock.advance(5000);
  const dock=await $.ui.mount(paneTarget());
  expect(await borders(dock)).toMatchObject({'摘要':'#ff8c00','外部輸入':'#ffffff'});
  await dock.unmount();
  const inline=await $.ui.mount(paneTarget('terminal','inline'));
  expect((await textNode(inline,'目標：')).props.color).toBe('#b24a00');
  await inline.press({key:'toggle-collapse'});
  expect((await textNode(inline,'claude-haiku-5-5')).props).toMatchObject({color:'#000000',backgroundColor:'#ffe0b0'});
});

test('a theme changed in Claude Code is picked up, and a failed read keeps the last one',{options:WARM},async($,on)=>{
  let read=claudeTheme('light');
  const h=host(on,{configRows:()=>read()});
  await begin($);
  const pane=await $.ui.mount(paneTarget());
  expect((await borders(pane))['摘要']).toBe('cyan');
  read=claudeTheme('dark');
  await h.clock.advance(5000);
  expect((await borders(pane))['摘要']).toBe('#ff8c00');
  read=()=>{ throw new Error('config read failed'); };
  await h.clock.advance(5000);
  expect((await borders(pane))['摘要']).toBe('#ff8c00');
});

test('a theme that cannot be read at start still opens the panel',{options:WARM},async($,on)=>{
  const h=host(on,{configRows:()=>{ throw new Error('config read failed'); }});
  await begin($);
  expect(h.record.opens.length).toBe(1);
  expect((await borders(await $.ui.mount(paneTarget())))['摘要']).toBe('#ff8c00');
});

test('a theme read that never answers does not stop page two from updating',async($,on)=>{
  let read=()=>[], tokens=1000;
  const h=host(on,{configRows:()=>read(),usage:()=>({startedAt:0,context:{percent:1,tokens,window:200000},rateLimits:[]})});
  await begin($);
  read=()=>deferred().promise;
  await h.clock.advance(5000);
  tokens=50000;
  await h.clock.advance(5000);
  expect(await renderedText(await onPageTwo(await $.ui.mount(paneTarget())))).toContain('50k / 200k');
});

test('only one theme read is open at a time, and its answer recolours without waiting for a tick',{options:WARM},async($,on)=>{
  const held=deferred();
  let reads=0, read=()=>[{key:'theme',value:'light'}];
  const h=host(on,{configRows:()=>{ reads+=1; return read(); }});
  await begin($);
  const pane=await $.ui.mount(paneTarget());
  read=()=>held.promise;
  const before=reads;
  await h.clock.advance(15000);
  expect(reads).toBe(before+1);
  held.resolve([{key:'theme',value:'dark'}]);
  await h.clock.settle();
  expect((await borders(pane))['摘要']).toBe('#ff8c00');
});

test('the three folded forms use the same separator',{options:WARM},async($,on)=>{
  const {h,pane}=await parkedPanel($,on);
  await h.clock.advance(2000);
  await pane.unmount();
  const pinned=h.record.statuses.at(-1);
  await $.ui.mount(statusTarget('mine'));
  const row=plain(h.record.statusLines.at(-1));
  const inline=await $.ui.mount(paneTarget('terminal','inline'));
  await inline.press({key:'toggle-collapse'});
  for(const shown of [pinned,row,await renderedText(inline)]) {
    expect(shown).toContain('‹‹‹');
    expect(shown).not.toContain(' | ');
  }
});

/** The Theme page, opened the way its tab does. */
const themePage=async($,placement='inline')=>{ const pane=await $.ui.mount(paneTarget('terminal',placement)); await pane.press({key:'page-3'}); return pane; };

for(const placement of ['dock','inline']) test(`the Theme page lists every theme, and only the unused ones can be applied (${placement})`,async($,on)=>{
  const h=host(on,{cwd:()=>CWD,git:()=>linked('main'),configRows:claudeTheme('dark-ansi')});
  await begin($);
  await h.clock.advance(5000);
  const pane=await themePage($,placement);
  const shown=await renderedText(pane);
  for(const text of ['深色使用中：預設（依 Claude Code 主題 dark-ansi）','預設','● 使用中','暖流','feat-x | main','\nfeat-x  ‹‹‹  main ']) expect(shown).toContain(text);
  expect(shown.trimEnd().split('\n').at(-1)).toBe('背景與分隔符號請到 /config 修改');
  expect((await nodesOf(pane,'Button')).filter(b=>b.props.key.startsWith('apply-')).map(b=>[b.props.key,b.props.label])).toEqual(['暖流','Catppuccin','Dracula','Tokyo Night','Everforest','Rosé Pine'].map(name=>[`apply-${name}`,'套用到深色']));
  const colourOf=async name=>(await nodesOf(pane,'Text')).find(text=>text.children.join('')===`${name} `).props.color;
  expect([await colourOf('預設'),await colourOf('暖流'),await colourOf('Dracula')]).toEqual(['cyan','#ff8c00','#ff79c6']);
});

for(const placement of ['dock','inline']) test(`choosing icons names the font they need and links to it (${placement})`,{options:{separator:'圖示'}},async($,on)=>{
  const h=host(on,{cwd:()=>CWD,git:()=>linked('main'),configRows:claudeTheme('dark-ansi')});
  await begin($);
  await h.clock.advance(5000);
  const pane=await themePage($,placement);
  const shown=await renderedText(pane);
  expect(shown).toContain('圖示若變成方框或問號，請安裝 Nerd Font 字型：');
  expect(shown).toContain('feat-x \uf418  main');
  expect((await nodesOf(pane,'Link')).map(link=>link.props.href)).toEqual(['https://www.nerdfonts.com/font-downloads']);
});

test('the font note stays away while no icon is drawn',async($,on)=>{
  host(on);
  await begin($);
  const pane=await themePage($);
  expect(await renderedText(pane)).not.toContain('Nerd Font');
  expect(await nodesOf(pane,'Link')).toEqual([]);
});

// The kit takes options from plugin.json, so a theme missing from either list there never becomes the active one.
for(const name of THEME_NAMES) for(const [field,background] of [['darkTheme','深色'],['lightTheme','淺色']]) test(`plugin.json offers ${name} as ${field}`,{options:{background,[field]:name}},async($,on)=>{
  host(on);
  await begin($);
  const applied=(await nodesOf(await themePage($),'Button')).map(b=>b.props.key).filter(key=>key.startsWith('apply-'));
  expect(applied).toEqual(THEME_NAMES.filter(other=>other!==name).map(other=>`apply-${other}`));
});

test('/attention 3 opens the Theme page',async($,on)=>{
  host(on);
  await begin($);
  await $.command.run({command:'attention',args:'3',origin:{kind:'composer'}});
  expect(await renderedText(await $.ui.mount(paneTarget()))).toContain('● Theme');
});

test('applying a theme writes one setting, after the view is stored',async($,on)=>{
  const h=host(on);
  await begin($);
  const pane=await themePage($);
  await pane.press({key:'apply-暖流'});
  expect(h.record.configSets).toEqual([{key:'attention-mod.darkTheme',value:'暖流'}]);
  expect(h.record.ui.page).toBe(3);
});

test('on a light background the button writes the light setting',{options:{background:'淺色'}},async($,on)=>{
  const h=host(on);
  await begin($);
  await (await themePage($)).press({key:'apply-暖流'});
  expect(h.record.configSets).toEqual([{key:'attention-mod.lightTheme',value:'暖流'}]);
});

test('a second press while the first is still being written does nothing',async($,on)=>{
  const held=deferred();
  const h=host(on,{configSet:()=>held.promise});
  await begin($);
  const pane=await themePage($);
  const first=pane.press({key:'apply-暖流'});
  await h.clock.settle();
  const second=pane.press({key:'apply-暖流'});
  await h.clock.settle();
  held.resolve({value:'暖流'});
  await first; await second;
  expect(h.record.configSets.length).toBe(1);
});

test('a refused write shows the reason without control characters and changes no colour',async($,on)=>{
  host(on,{configSet:()=>({deny:'鎖\u001b[31m定'})});
  await begin($);
  const pane=await themePage($);
  await pane.press({key:'apply-暖流'});
  const shown=await renderedText(pane);
  expect(shown).toContain('鎖[31m定');
  expect(shown).not.toContain('\u001b');
  expect(shown).toContain('套用到深色');
});

test('a write that throws says the setting could not be written',async($,on)=>{
  host(on,{configSet:()=>{ throw new Error('disk full'); }});
  await begin($);
  const pane=await themePage($);
  await pane.press({key:'apply-暖流'});
  expect(await renderedText(pane)).toContain('無法寫入設定');
});

test('a note that cannot be saved stops the write, because the reload would drop its text',async($,on)=>{
  const h=host(on,{cwd:()=>CWD,git:()=>linked('main'),storeWriteFails:true});
  await begin($);
  await h.clock.settle();
  await $.command.run({command:'attention',args:'4',origin:{kind:'composer'}});
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.input({key:'attention-notes',text:'draft',kind:'change'});
  await pane.press({key:'page-3'});
  await pane.press({key:'apply-暖流'});
  expect(h.record.configSets).toEqual([]);
  expect(await renderedText(pane)).toContain('Quick Notes 有文字還沒存好');
});

test('applying while a note is being written asks for another press, which then goes through',async($,on)=>{
  const held=deferred();
  const h=host(on,{cwd:()=>CWD,git:()=>linked('main'),storeWrite:()=>held.promise});
  await begin($);
  await h.clock.settle();
  await $.command.run({command:'attention',args:'4',origin:{kind:'composer'}});
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.input({key:'attention-notes',text:'draft',kind:'change'});
  // Leaving the page starts the write, which stays open; the presses are not awaited because they wait for it.
  const turned=pane.press({key:'page-3'});
  await h.clock.settle();
  const early=pane.press({key:'apply-暖流'});
  await h.clock.settle();
  expect(h.record.configSets).toEqual([]);
  expect(await renderedText(pane)).toContain('Quick Notes 正在存檔，請再按一次「套用」');
  held.resolve();
  await turned; await early;
  await pane.press({key:'apply-暖流'});
  expect(h.record.configSets).toEqual([{key:'attention-mod.darkTheme',value:'暖流'}]);
});

test('a refused write can be tried again',async($,on)=>{
  const answers=[{deny:'鎖定'},{value:'暖流'}];
  const h=host(on,{configSet:()=>answers.shift()});
  await begin($);
  const pane=await themePage($);
  await pane.press({key:'apply-暖流'});
  expect(await renderedText(pane)).toContain('鎖定');
  await pane.press({key:'apply-暖流'});
  expect(h.record.configSets.length).toBe(2);
  expect(await renderedText(pane)).not.toContain('鎖定');
});

test('the view is stored before the setting is written',async($,on)=>{
  let atWrite;
  const h=host(on,{configSet:()=>{ atWrite=h.record.ui; return {value:'暖流'}; }});
  await begin($);
  const pane=await themePage($);
  // Turning to the page stored the view too, so that copy is taken away first.
  h.record.ui=undefined;
  await pane.press({key:'apply-暖流'});
  expect(atWrite).toMatchObject({page:3});
});

test('an unsaved note is stored before the setting is written',async($,on)=>{
  let atWrite, fails=true;
  const h=host(on,{cwd:()=>CWD,git:()=>linked('main'),storeWrite:()=>{ if(fails) throw new Error('store write failed'); },configSet:()=>{ atWrite=[...h.record.sets]; return {value:'暖流'}; }});
  await begin($);
  await h.clock.settle();
  await $.command.run({command:'attention',args:'4',origin:{kind:'composer'}});
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.input({key:'attention-notes',text:'draft',kind:'change'});
  // Leaving the page tries to save as well; that try fails, so only the apply button can have stored the text.
  await pane.press({key:'page-3'});
  expect(h.record.sets).toEqual([]);
  fails=false;
  await pane.press({key:'apply-暖流'});
  expect(atWrite).toEqual([{key:'notes:/repo/.git',value:'draft'}]);
});

test('the panel waits for the theme before it opens',async($,on)=>{
  const held=deferred();
  const h=host(on,{configRows:()=>held.promise});
  const started=begin($);
  await h.clock.settle();
  expect(h.record.opens.length).toBe(0);
  held.resolve([]);
  await started;
  expect(h.record.opens.length).toBe(1);
});

for(const [placement,accent] of [['dock','#ff8c00'],['inline','#b24a00']]) test(`the Theme page draws names in the shades of the place it is in (${placement})`,{options:{background:'淺色',lightTheme:'暖流'}},async($,on)=>{
  host(on,{configRows:claudeTheme('dark-ansi')});
  await begin($);
  const pane=await themePage($,placement);
  expect((await nodesOf(pane,'Text')).find(text=>text.children.join('')==='暖流 ').props.color).toBe(accent);
});

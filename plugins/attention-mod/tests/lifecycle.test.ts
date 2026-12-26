import {test,expect} from 'claude-code/testing';
import {host,begin,prompt,paneTarget,renderedText,append} from './fixtures.js';

test('clear recovers when the session ID changes without any new start event',async($,on)=>{
  const h=host(on);
  await begin($);
  await prompt($,'old task');
  await h.clock.advance(1000);
  await $.session.end({reason:'clear',sessionId:'session-one',resume:{}});
  await h.clock.advance(60000);
  expect(h.record.models.length).toBe(1);
  h.setSession('new-session-after-clear');
  await prompt($,'fresh task');
  await h.clock.advance(2000);
  expect(h.record.models.length).toBe(2);
  expect(JSON.parse(h.record.models[1].request.prompt).sources.some(s=>s.text==='fresh task')).toBe(true);
  expect(JSON.parse(h.record.models[1].request.prompt).sources.some(s=>s.text==='old task')).toBe(false);
});

test('resume restores idle conversation without a start event or new prompt',async($,on)=>{
  let reads=0;
  const h=host(on,{readMessages:()=>({value:++reads===1?[]:[{role:'user',text:'resumed task',toolUses:[]}]})});
  await begin($);
  await h.clock.settle();
  await $.session.end({reason:'resume',sessionId:'session-one',resume:{}});
  h.setSession('resumed-session');
  await h.clock.advance(2000);
  expect(h.record.models.length).toBe(1);
  expect(JSON.parse(h.record.models[0].request.prompt).sources.some(s=>s.text==='resumed task')).toBe(true);
});

test('new prompt and clear invalidate late summaries without releasing their lock',async($,on)=>{
  let answer;
  const h=host(on,{model:e=>new Promise(resolve=>{answer=()=>resolve({value:{isAnswered:true,text:JSON.stringify({goal:{text:'old-task',sources:[JSON.parse(e.prompt).sources[0].id]},context:null,evidence:null}),usage:{}}});})});
  await begin($);
  await prompt($,'old-task');
  await h.clock.advance(1000);
  await prompt($,'new-task');
  await $.session.end({reason:'clear',sessionId:'session-one',resume:{}});
  h.setSession('session-two');
  await prompt($,'fresh-task');
  await h.clock.advance(60000);
  expect(h.record.models.length).toBe(1);
  answer();
  await h.clock.settle();
  const pane=await $.ui.mount(paneTarget());
  expect(await renderedText(pane)).not.toContain('old-task');
  await h.clock.advance(1000);
  expect(h.record.models.length).toBe(2);
  answer();
  await h.clock.settle();
});
test('failed revision is attempted once and malformed update preserves previous snapshot age',async($,on)=>{
  let count=0;
  const h=host(on,{model:e=>({value:++count===1?{isAnswered:true,text:JSON.stringify({goal:{text:'task',sources:[JSON.parse(e.prompt).sources[0].id]},context:null,evidence:null}),usage:{}}:{isAnswered:true,text:'bad json',usage:{}}})});
  await begin($);
  await prompt($,'task');
  await h.clock.advance(1000);
  await append($,'a1','new evidence');
  await h.clock.advance(59999);
  expect(count).toBe(1);
  await h.clock.advance(1);
  expect(count).toBe(2);
  await h.clock.advance(120000);
  expect(count).toBe(2);
  const pane=await $.ui.mount(paneTarget());
  expect(await renderedText(pane)).toContain('摘要更新失敗');
  expect(await renderedText(pane)).toContain('脈絡與證據更新：3 分 0 秒前');
});

test('restoration retains actual user goal before tool-result user rows',async($,on)=>{
  const h=host(on,{messages:[{role:'user',text:'修正登入',toolUses:[]},{role:'assistant',text:'Claude 懷疑 token 過期',toolUses:[]},{role:'user',text:'',toolUses:[],toolResults:[{tool_use_id:'t',text:'test failed',isError:true}]}]});
  await begin($);
  await h.clock.advance(1000);
  const data=JSON.parse(h.record.models[0].request.prompt);
  expect(data.goalSource).not.toBe(null);
  expect(data.sources.find(s=>s.id === data.goalSource).text).toBe('修正登入');
  expect(data.sources.some(s=>s.text.includes('Claude 懷疑'))).toBe(true);
});

test('restoration excludes native local-command output and system wrappers',async($,on)=>{
  const h=host(on,{messages:[{role:'user',text:'real task',toolUses:[]},{role:'user',text:'<local-command-stdout>previous generated summary</local-command-stdout>',toolUses:[]},{role:'user',text:'<command-name>/clear</command-name>',toolUses:[]},{role:'user',text:'<system-reminder>irrelevant wrapper</system-reminder>',toolUses:[]}]});
  await begin($);
  await h.clock.advance(1000);
  const data=JSON.parse(h.record.models[0].request.prompt);
  expect(data.sources.length).toBe(1);
  expect(data.sources[0].text).toBe('real task');
});

test('new prompt during a transcript read rejects the old bootstrap',async($,on)=>{
  let release;
  const h=host(on,{readMessages:()=>new Promise(r=>{release=()=>r({value:[{role:'user',text:'old goal',toolUses:[]}]});})});
  await begin($);
  await h.clock.settle();
  await prompt($,'fresh goal');
  release();
  await h.clock.advance(1000);
  const data=JSON.parse(h.record.models[0].request.prompt);
  expect(data.sources.some(s=>s.text === 'fresh goal')).toBe(true);
  expect(data.sources.some(s=>s.text === 'old goal')).toBe(false);
});

test('resume retries bootstrap after an earlier generation read settles',async($,on)=>{
  let release;
  let reads=0;
  const h=host(on,{readMessages:()=>++reads===1?new Promise(r=>{release=()=>r({value:[{role:'user',text:'old goal',toolUses:[]}]});}):{value:[{role:'user',text:'resumed goal',toolUses:[]}]}});
  await begin($);
  await h.clock.settle();
  await $.session.end({reason:'resume',sessionId:'session-one',resume:{}});
  h.setSession('resumed');
  release();
  await h.clock.advance(2000);
  expect(reads).toBe(2);
  expect(JSON.parse(h.record.models[0].request.prompt).sources.some(s=>s.text==='resumed goal')).toBe(true);
});

test('API rejection and timeout retain old summary without retrying the same revision',async($,on)=>{
  let count=0;
  const h=host(on,{model:e=>++count===1?{value:{isAnswered:true,text:JSON.stringify({goal:{text:'task',sources:[JSON.parse(e.prompt).sources[0].id]},context:null,evidence:null}),usage:{}}}:count===2?{deny:'fixture policy refused'}:{value:{isAnswered:false,reason:'aborted',usage:{}}}});
  await begin($);
  await prompt($,'task');
  await h.clock.advance(1000);
  await append($,'a1','fixture update');
  await h.clock.advance(60000);
  let pane=await $.ui.mount(paneTarget());
  expect(await renderedText(pane)).toContain('摘要更新失敗');
  expect(await renderedText(pane)).toContain('目標：task');
  await pane.unmount();
  await append($,'a2','fixture update 2');
  await h.clock.advance(60000);
  await h.clock.advance(120000);
  expect(count).toBe(3);
  pane=await $.ui.mount(paneTarget());
  expect(await renderedText(pane)).toContain('脈絡與證據更新：4 分 0 秒前');
});

test('a dropped prompt is passed through without changing the task or requesting another summary',async($,on)=>{
  const h=host(on,{submit:e=>e.text==='blocked task'?{drop:'refused'}:{text:e.text}});
  await begin($);
  await prompt($,'accepted task');
  await h.clock.advance(1000);
  expect(await prompt($,'blocked task')).toEqual({drop:'refused'});
  await h.clock.advance(120000);
  expect(h.record.models.length).toBe(1);
});

// Managed machines route classic.SessionStart past user-tier plugins, so the native ID is the only signal.
test('a fork changes the session ID without an end and resets the conversation',async($,on)=>{
  let reads=0;
  const h=host(on,{readMessages:()=>({value:++reads===1?[]:[{role:'user',text:'forked transcript',toolUses:[]}]})});
  await begin($);
  await prompt($,'parent task');
  await h.clock.advance(1000);
  expect(h.record.models.length).toBe(1);
  h.setSession('forked-session');
  // The timer alone notices the new ID: it resets and reads the forked transcript, with no prompt sent.
  await h.clock.advance(1000);
  expect(reads).toBe(2);
  await h.clock.advance(60000);
  const sources=JSON.parse(h.record.models.at(-1).request.prompt).sources;
  expect(sources.some(s=>s.text==='forked transcript')).toBe(true);
  expect(sources.some(s=>s.text==='parent task')).toBe(false);
});

test('a prompt sent right after a fork, before the timer sees the new ID, is kept',async($,on)=>{
  const h=host(on);
  await begin($);
  await prompt($,'parent task');
  await h.clock.advance(1000);
  h.setSession('forked-session');
  await prompt($,'forked task');
  await h.clock.advance(60000);
  const sources=JSON.parse(h.record.models.at(-1).request.prompt).sources;
  expect(sources.some(s=>s.text==='forked task')).toBe(true);
  expect(sources.some(s=>s.text==='parent task')).toBe(false);
});

const view=patch=>({parked:false,closed:false,collapsed:false,page:1,...patch});
const statusLine={plugin:'attention-mod',surface:'terminal',component:'StatusLine',requestId:'status',props:{text:'mine',isManaged:false,isWorking:false,maxRows:5,columns:120}};

test('a panel folded before a reload stays folded, with its row filled in at once',async($,on)=>{
  // Folding does not mark the panel closed: the host does not raise ui.close for this mod's own close.
  const h=host(on,{ui:view({parked:true})});
  await begin($);
  expect(h.record.opens).toEqual([]);
  // The text an earlier load pinned is unknown to this one, so it is cleared once.
  expect(h.record.statuses).toEqual([undefined]);
  await h.clock.advance(1000);
  await $.ui.mount(statusLine);
  expect(h.record.statusLines.at(-1)).toContain('claude-haiku-5-5');
});

test('a panel closed before a reload stays closed',async($,on)=>{
  const h=host(on,{ui:view({closed:true})});
  await begin($);
  expect(h.record.opens).toEqual([]);
  expect(h.record.statuses).toEqual([]);
});

test('the page and the inline fold come back after a reload',async($,on)=>{
  const h=host(on,{ui:view({page:2,collapsed:true})});
  await begin($);
  expect(h.record.opens.length).toBe(1);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  expect(await renderedText(pane)).toContain('展開面板');
  await pane.press({key:'toggle-collapse'});
  expect(await renderedText(pane)).toContain('● 更多');
});

test('a stored view that cannot be read opens the panel as usual',async($,on)=>{
  const h=host(on,{ui:()=>{ throw new Error('state read failed'); }});
  await begin($);
  expect(h.record.opens.length).toBe(1);
});

test('folding, turning a page, reopening and closing are each stored',async($,on)=>{
  const h=host(on);
  await begin($);
  const inline=await $.ui.mount(paneTarget('terminal','inline'));
  await inline.press({key:'page-2'});
  expect(h.record.ui).toMatchObject({page:2,collapsed:false});
  await inline.press({key:'toggle-collapse'});
  expect(h.record.ui).toMatchObject({page:2,collapsed:true});
  await inline.unmount();
  const dock=await $.ui.mount(paneTarget());
  await dock.press({key:'toggle-collapse'});
  expect(h.record.ui).toMatchObject({parked:true});
  await $.command.run({command:'attention',args:'1',origin:{kind:'composer'}});
  expect(h.record.ui).toMatchObject({parked:false,closed:false,page:1});
});

test('an open panel put back by a reload has its session values at once, not after five ticks',async($,on)=>{
  const h=host(on,{ui:view({page:2})});
  await begin($);
  await h.clock.advance(1000);
  expect(await renderedText(await $.ui.mount(paneTarget('terminal','inline')))).toContain('模型：claude-haiku-5-5');
});

test('the view is stored again after /clear, which empties what the session kept',async($,on)=>{
  const h=host(on);
  await begin($);
  const dock=await $.ui.mount(paneTarget());
  await dock.press({key:'toggle-collapse'});
  await $.session.end({reason:'clear',sessionId:'session-one',resume:{}});
  h.record.ui=undefined;
  h.setSession('session-two');
  await h.clock.advance(1000);
  expect(h.record.ui).toMatchObject({parked:true,page:1});
});

const deferred=()=>{ let resolve,reject; const promise=new Promise((a,b)=>{ resolve=a; reject=b; }); return {promise,resolve,reject}; };
const never=()=>new Promise(()=>{});
/** Starts a session whose reads are still open. The start is wrapped: an async function returning the bare promise would wait for it. */
const beginHeld=async($,h,e={})=>{ const started=$.session.start({cwd:'/fixture',surface:'terminal',isInteractive:true,...e}); await h.clock.settle(); return {promise:started}; };
/** Goes past the startup wait with the view read still open. */
const beginLate=async($,h,e={})=>{ const {promise}=await beginHeld($,h,e); await h.clock.advance(2000); await promise; };

test('a theme read that never answers opens the panel after two seconds',async($,on)=>{
  const h=host(on,{configRows:never});
  const {promise}=await beginHeld($,h);
  await h.clock.advance(1999);
  expect(h.record.opens.length).toBe(0);
  await h.clock.advance(1);
  await promise;
  expect(h.record.opens.length).toBe(1);
});

test('a view read that never answers ends the start without opening the panel',async($,on)=>{
  const h=host(on,{ui:never});
  await beginLate($,h);
  expect(h.record.opens).toEqual([]);
});

test('two hung reads share one two-second wait',async($,on)=>{
  const h=host(on,{ui:never,configRows:never});
  await beginLate($,h);
  expect(h.record.opens).toEqual([]);
});

test('a late view that was open opens the panel on its page',async($,on)=>{
  const held=deferred();
  const h=host(on,{ui:()=>held.promise});
  await beginLate($,h);
  held.resolve(view({page:2}));
  await h.clock.settle();
  expect(h.record.opens.length).toBe(1);
  expect(await renderedText(await $.ui.mount(paneTarget()))).toContain('● 更多');
});

test('a late view that was folded stays folded and waits for the status line',async($,on)=>{
  const held=deferred();
  const h=host(on,{ui:()=>held.promise});
  await beginLate($,h);
  await h.clock.advance(3000);
  held.resolve(view({parked:true}));
  await h.clock.settle();
  await h.clock.advance(1000);
  expect(h.record.opens).toEqual([]);
  // Only the clear of what an earlier load may have pinned: the plain-text row still gives the status line its two ticks.
  expect(h.record.statuses).toEqual([undefined]);
  await $.ui.mount(statusLine);
  expect(h.record.statusLines.at(-1)).toContain('claude-haiku-5-5');
});

test('a late view that was closed stays closed',async($,on)=>{
  const held=deferred();
  const h=host(on,{ui:()=>held.promise});
  await beginLate($,h);
  held.resolve(view({closed:true}));
  await h.clock.settle();
  expect(h.record.opens).toEqual([]);
});

test('a late answer that nothing was stored opens the panel',async($,on)=>{
  const held=deferred();
  const h=host(on,{ui:()=>held.promise});
  await beginLate($,h);
  held.resolve(undefined);
  await h.clock.settle();
  expect(h.record.opens.length).toBe(1);
});

test('a view read that fails late leaves the panel closed and the stored view alone',async($,on)=>{
  const held=deferred();
  const stored=()=>held.promise;
  const h=host(on,{ui:stored});
  await beginLate($,h);
  held.reject(new Error('state read failed'));
  await h.clock.settle();
  expect(h.record.opens).toEqual([]);
  expect(h.record.ui).toBe(stored);
});

test('a late view does not open a panel without a person',async($,on)=>{
  const held=deferred();
  const h=host(on,{ui:()=>held.promise});
  await beginLate($,h,{surface:null,isInteractive:false});
  held.resolve(view({}));
  await h.clock.settle();
  expect(h.record.opens).toEqual([]);
});

test('a late view after the session ended opens nothing',async($,on)=>{
  const held=deferred();
  const h=host(on,{ui:()=>held.promise});
  await beginLate($,h);
  await $.session.end({reason:'other',sessionId:'session-one'});
  held.resolve(view({}));
  await h.clock.settle();
  expect(h.record.opens).toEqual([]);
});

/** Starts with the view answered at once and the theme still open, and stops half a second in. */
const beginThemeHeld=async($,on,options)=>{
  const theme=deferred();
  const h=host(on,{...options,configRows:()=>theme.promise});
  const {promise}=await beginHeld($,h);
  await h.clock.advance(500);
  return {h,theme,promise};
};

test('/attention while only the theme is awaited stays on the stored page and opens the panel once',async($,on)=>{
  const {h,promise}=await beginThemeHeld($,on,{ui:view({page:3})});
  await $.command.run({command:'attention',args:'',origin:{kind:'composer'}});
  await h.clock.advance(1500);
  await promise;
  expect(h.record.opens.length).toBe(1);
  expect(h.record.ui).toMatchObject({closed:false,page:3});
});

test('a stored fold is on screen while only the theme is awaited',async($,on)=>{
  await beginThemeHeld($,on,{ui:view({collapsed:true})});
  expect(await renderedText(await $.ui.mount(paneTarget('terminal','inline')))).toContain('展開面板');
});

test('/attention on a folded panel while only the theme is awaited clears the pinned row and opens once',async($,on)=>{
  const {h,theme,promise}=await beginThemeHeld($,on,{ui:view({parked:true})});
  const cleared=h.record.statuses.length;
  expect(h.record.statuses).toEqual([undefined]);
  await $.command.run({command:'attention',args:'',origin:{kind:'composer'}});
  expect(h.record.statuses.slice(cleared)).toEqual([undefined]);
  theme.resolve([]);
  await promise;
  expect(h.record.opens.length).toBe(1);
  expect(h.record.ui).toMatchObject({parked:false,closed:false});
});

test('/clear while only the theme is awaited keeps a new panel open',async($,on)=>{
  const {h,theme,promise}=await beginThemeHeld($,on,{});
  await $.session.end({reason:'clear',sessionId:'session-one',resume:{}});
  h.setSession('session-two');
  await h.clock.advance(1000);
  expect(h.record.ui).toMatchObject({closed:false});
  theme.resolve([]);
  await promise;
  expect(h.record.opens.length).toBe(1);
});

test('the theme read does not wait for the view read',async($,on)=>{
  let reads=0;
  const h=host(on,{ui:never,configRows:()=>{ reads+=1; return []; }});
  await beginHeld($,h);
  expect(reads).toBe(1);
});

test('/attention without a page wins over a late stored view',async($,on)=>{
  const held=deferred();
  const h=host(on,{ui:()=>held.promise});
  await beginLate($,h);
  await $.command.run({command:'attention',args:'',origin:{kind:'composer'}});
  held.resolve(view({closed:true,page:3}));
  await h.clock.settle();
  expect(h.record.opens.length).toBe(1);
  expect(h.record.ui).toMatchObject({closed:false,page:1});
});

test('/attention clears a row an earlier load pinned, even when the stored view never arrives',async($,on)=>{
  const h=host(on,{ui:never});
  await beginLate($,h);
  await $.command.run({command:'attention',args:'',origin:{kind:'composer'}});
  expect(h.record.statuses).toEqual([undefined]);
});

test('/clear before the start has read anything stores the view as closed',async($,on)=>{
  const registering=deferred();
  const h=host(on,{register:()=>registering.promise,ui:view({closed:true})});
  await beginHeld($,h);
  await $.session.end({reason:'clear',sessionId:'session-one',resume:{}});
  h.record.ui=undefined;
  h.setSession('session-two');
  await prompt($,'next');
  expect(h.record.ui).toMatchObject({closed:true});
  registering.resolve(undefined);
});

test('/clear before the start has read anything, bound only after the read, still stores the view as closed',async($,on)=>{
  const registering=deferred();
  const h=host(on,{register:()=>registering.promise,ui:view({closed:true})});
  const {promise}=await beginHeld($,h);
  await $.session.end({reason:'clear',sessionId:'session-one',resume:{}});
  h.record.ui=undefined;
  registering.resolve(undefined);
  await promise;
  h.setSession('session-two');
  await h.clock.advance(1000);
  expect(h.record.ui).toMatchObject({closed:true});
  expect(h.record.opens).toEqual([]);
});

/** /clear within the startup wait, with the new session bound while the view read is still open. */
const clearInTime=async($,on)=>{
  const held=deferred();
  const h=host(on,{ui:()=>held.promise});
  const {promise}=await beginHeld($,h);
  await $.session.end({reason:'clear',sessionId:'session-one',resume:{}});
  h.record.ui=undefined;
  h.setSession('session-two');
  await h.clock.advance(1000);
  expect(h.record.ui).toMatchObject({closed:true});
  return {h,held,promise};
};

test('a view read in time after /clear replaces the stand-in stored for the new session',async($,on)=>{
  const {h,held,promise}=await clearInTime($,on);
  held.resolve(view({page:2}));
  await promise;
  await h.clock.settle();
  expect(h.record.ui).toMatchObject({closed:false,page:2});
  expect(h.record.opens.length).toBe(1);
});

test('a view read that fails in time after /clear keeps the panel closed',async($,on)=>{
  const {h,held,promise}=await clearInTime($,on);
  held.reject(new Error('state read failed'));
  await promise;
  await h.clock.settle();
  expect(h.record.opens).toEqual([]);
  expect(h.record.ui).toMatchObject({closed:true});
});

test('/attention during the startup wait opens the panel once and wins over the stored view',async($,on)=>{
  const held=deferred();
  const h=host(on,{ui:()=>held.promise});
  const {promise}=await beginHeld($,h);
  await h.clock.advance(500);
  await $.command.run({command:'attention',args:'2',origin:{kind:'composer'}});
  await h.clock.advance(1500);
  await promise;
  expect(h.record.opens.length).toBe(1);
  held.resolve(view({closed:true,page:3}));
  await h.clock.settle();
  expect(h.record.opens.length).toBe(1);
  expect(h.record.ui).toMatchObject({closed:false,page:2});
  expect(await renderedText(await $.ui.mount(paneTarget()))).toContain('● 更多');
});

test('a page turned after the wait is not put back by a late view',async($,on)=>{
  const held=deferred();
  const h=host(on,{ui:()=>held.promise});
  await beginLate($,h);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'page-2'});
  held.resolve(view({page:3}));
  await h.clock.settle();
  expect(await renderedText(pane)).toContain('● 更多');
  expect(h.record.ui).toMatchObject({closed:false,page:2});
  expect(h.record.opens).toEqual([]);
});

for(const placement of ['dock','inline']) test(`folding before the view is known is kept (${placement})`,async($,on)=>{
  const held=deferred();
  const h=host(on,{ui:()=>held.promise});
  await beginLate($,h);
  await (await $.ui.mount(paneTarget('terminal',placement))).press({key:'toggle-collapse'});
  const folded=placement==='dock' ? {parked:true,collapsed:false,closed:false} : {parked:false,collapsed:true,closed:false};
  expect(h.record.ui).toMatchObject(folded);
  held.resolve(view({page:3}));
  await h.clock.settle();
  expect(h.record.ui).toMatchObject({...folded,page:1});
  expect(h.record.opens).toEqual([]);
});

/** /clear while the view read is still open. The host empties what the session kept. */
const clearHeld=async($,h)=>{
  await beginLate($,h);
  await $.session.end({reason:'clear',sessionId:'session-one',resume:{}});
  h.record.ui=undefined;
  h.setSession('session-two');
  await h.clock.advance(1000);
};

test('/clear before the view is known stores it as closed, and the late view replaces that',async($,on)=>{
  const held=deferred();
  const h=host(on,{ui:()=>held.promise});
  await clearHeld($,h);
  expect(h.record.ui).toMatchObject({closed:true});
  held.resolve(view({parked:true}));
  await h.clock.settle();
  expect(h.record.ui).toMatchObject({parked:true,closed:false});
  expect(h.record.opens).toEqual([]);
});

test('/clear before the view is known, then nothing stored, keeps the panel closed',async($,on)=>{
  const held=deferred();
  const h=host(on,{ui:()=>held.promise});
  await clearHeld($,h);
  held.resolve(undefined);
  await h.clock.settle();
  expect(h.record.opens).toEqual([]);
  expect(h.record.ui).toMatchObject({closed:true});
});

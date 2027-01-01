import {mock} from 'claude-code/testing';

export const paneTarget=(surface='terminal',placement='dock',requestId='attention-mod')=>({plugin:'attention-mod',surface,component:'Pane',requestId,viewport:{columns:140,rows:40},props:{title:'Attention',isFocused:false,bodyColumns:40,placement,scroll:{offset:0,bodyRows:20},view:{}}});

/** Stub the native host before the test's first dispatch. */
export function host(on, options={}) {
  const clock=mock.clock(on);
  // `ops` keeps reads and writes in the order they happened, so a test can check one came before another.
  const record={opens:[],prompts:[],models:[],commands:[],closes:[],statuses:[],statusLines:[],usage:[],stored:[],sets:[],deletes:[],ops:[],configSets:[],ui:options.ui};
  let sessionId='session-one';
  on('session.id',()=>({value:sessionId}));
  on('session.messages',()=>options.readMessages ? options.readMessages() : {value:options.messages ?? []});
  on('command.register',async($,e)=>{record.commands.push(e);await options.register?.();return {value:{command:e.name}};});
  on('ui.open',($,e)=>{record.opens.push(e);return {value:{isPlaced:true}};});
  on('session.start',($,e)=>({cwd:e.cwd}));
  on('session.end',($,e)=>({sessionId:e.sessionId}));
  on('prompt.submit',($,e)=>{record.prompts.push(e);return options.submit ? options.submit(e) : {text:e.text};});
  on('command.run',()=>({}));
  on('tool.call',($,e)=>options.tool ? options.tool(e) : {result:'fixture-output'});
  // Allow by default. In the runtime we tested, an 'ask' is denied at once, so the call never shows as running.
  on('tool.check',()=>({decision:options.check?.() ?? 'allow'}));
  on('turn.start',()=>({turnId:'turn-one'}));
  on('turn.complete',()=>({text:''}));
  // The panel's own reads. The defaults hide the worktree and subagent rows, so tests that do not ask for them keep the 0.2.0 layout.
  on('process.run',async($,e)=>({value:options.git ? await options.git(e) : {exitCode:128,stdout:'',stderr:'fatal: not a git repository'}}));
  on('session.cwd',async()=>({value:options.cwd ? await options.cwd() : '/repo/worktrees/feat-x'}));
  on('agent.list',async()=>({value:options.agents ? await options.agents() : null}));
  // The permission mode the engine keeps; `mode` may be a function, so a test can make the read fail.
  // A throw is answered as a deny, here and for `ui`: a hook that throws is only skipped, and the read would then find nothing instead of failing.
  on('state.get',{plugin:'engine',key:'mode'},async()=>{ try { return {value:{value:typeof options.mode === 'function' ? await options.mode() : options.mode ?? 'default',version:1}}; } catch(error) { return {deny:error.message}; } });
  // The view kept across a reload: `ui` is what an earlier load stored, or a function that may throw or hold the read open; `record.ui` is the stored view now.
  on('state.get',{plugin:'attention-mod',key:'ui'},async()=>{ try { return {value:{value:typeof record.ui === 'function' ? await record.ui() : record.ui,version:1}}; } catch(error) { return {deny:error.message}; } });
  on('state.set',{plugin:'attention-mod',key:'ui'},($,e)=>{ record.ui=e.value; return {value:{isSet:true,version:2}}; });
  on('ui.close',($,e)=>{record.closes.push(e.id);return {value:undefined};});
  on('ui.status',($,e)=>{record.statuses.push(e.text);return {value:undefined};});
  // The status line's bottom records the text that reached the engine, after the panel's hook had its turn.
  on('ui.render',($,e)=>{ if(e.component === 'StatusLine') record.statusLines.push(e.props.text); return e.component === 'AskUserQuestion' ? {type:'engine',ref:1} : $.ui.resolve(e).Text({children:'native-component'}); });
  on('model.complete',($,e)=>{record.models.push({request:e,at:clock.now()});return options.model ? options.model(e) : {value:{isAnswered:false,reason:'empty-reply',usage:{}}};});
  // The session reads of page two. Defaults: a model name, no rate-limit reading, no context breakdown.
  // `usage` may be a function, so a test can make a later read fail.
  // `sessionModel` may be a function, so a test can hold the read open.
  on('session.model',async()=>{ if(options.modelFails) throw new Error('model read failed'); const model = typeof options.sessionModel === 'function' ? await options.sessionModel() : options.sessionModel; return {value:model ?? 'claude-haiku-5-5'}; });
  on('session.usage',($,e)=>{ record.usage.push(e); const usage = typeof options.usage === 'function' ? options.usage() : options.usage; return {value:usage ?? {startedAt:0, context:{window:200000}, rateLimits:[]}}; });
  // The /config menu: `configRows` gives its rows and may throw; `configSet` answers a write, which is accepted by default.
  on('config.list',async()=>({value:options.configRows ? await options.configRows() : []}));
  on('config.set',async($,e)=>{ record.configSets.push({key:e.key,value:e.value}); record.ops.push(`config ${e.key}`); return options.configSet ? await options.configSet(e) : {value:e.value}; });
  // Quick Notes' store, as a test host: it keeps what is written and gives each write a version, as the real one does.
  // Versions are opaque: measured on 2.1.358 they do not count up, and a plain write moves them too. 0 means unset.
  // `store` answers the first read of a key and stands for what an earlier session left; the keys read are recorded.
  const held=new Map();
  let writes=0;
  const put=(key,value)=>{ writes+=1; const version=(writes*7919)%104729+1; held.set(key,{value,version}); return version; };
  // `storeLeft` is the whole store an earlier session left, so `keys` lists it before anything is read.
  for (const [key,value] of Object.entries(options.storeLeft ?? {})) put(key,value);
  const drop=key=>{ held.set(key,{value:undefined,version:0}); return 0; };
  const versionOf=key=>held.get(key)?.version ?? 0;
  const missed=e=>e.ifVersion !== undefined && e.ifVersion !== versionOf(e.key);
  on('store.get', async ($, e) => {
    record.stored.push(e.key); record.ops.push(`get ${e.key}`);
    if (!held.has(e.key)) { const seed=options.store ? await options.store(e.key) : undefined; if (!held.has(e.key)) { if (seed === undefined) drop(e.key); else put(e.key,seed); } }
    const {value,version}=held.get(e.key);
    // `storeRead` holds an answer open after it was read, so a test can edit the note while a read is in flight.
    if (options.storeRead) await options.storeRead(e.key);
    return e.isVersioned ? {value,version} : {value};
  });
  // `storeWriteFails` makes every write reject, so a test can see the panel report it. An attempt is recorded in `ops` before the rejection, so a test can count retries.
  // `storeWrite` runs before each write and may hold it open or reject it, so a test can edit the note while a write is in flight.
  // A write whose `ifVersion` missed lands nowhere, so it is in `ops` but not in `sets` or `deletes`.
  on('store.set', async ($, e) => {
    record.ops.push(`set ${e.key}`);
    if (options.storeWrite) await options.storeWrite(e.key);
    if (options.storeWriteFails) throw new Error('store write failed');
    if (missed(e)) return {value:{isSet:false,version:versionOf(e.key)}};
    record.sets.push({key:e.key, value:e.value});
    const version=put(e.key,e.value);
    return {value:e.ifVersion === undefined ? undefined : {isSet:true,version}};
  });
  on('store.delete', async ($, e) => {
    record.ops.push(`delete ${e.key}`);
    if (options.storeWriteFails) throw new Error('store write failed');
    if (missed(e)) return {value:{isDeleted:false,version:versionOf(e.key)}};
    record.deletes.push(e.key);
    drop(e.key);
    return {value:e.ifVersion === undefined ? undefined : {isDeleted:true,version:0}};
  });
  on('store.keys', () => ({value:[...held].filter(([,entry])=>entry.version !== 0).map(([key])=>key)}));
  // Another session on the same store: its writes reach the store without passing through this panel or `record`.
  const other={write:(key,value)=>{ put(key,value); }, remove:key=>{ drop(key); }};
  const storeNow=()=>Object.fromEntries([...held].filter(([,entry])=>entry.version !== 0).map(([key,entry])=>[key,entry.value]));
  // The bottom of the turn.step chain: an empty reply, so a test only sees what the panel's hook recorded.
  // `step` may hold the request open and sets the usage the reply reports.
  on('turn.step', async function*($,e){ const usage=options.step ? await options.step(e) : null; return {turnId:e.turnId, index:e.index, text:'', answer:'', toolUses:[], stopReason:'end_turn', usage}; });
  return {clock,record,other,storeNow,setSession:id=>{sessionId=id;}};
}

export const begin=$=>$.session.start({cwd:'/fixture',surface:'terminal',isInteractive:true});
export const prompt=($,text)=>$.prompt.submit({text,wait:false,origin:{kind:'composer'}});
export const append=($,id,text)=>$.tool.call({tool:'Bash',command:text,tool_use_id:id});
/** Flatten each drawn row to its visible text, so styled label/value spans still read as one line. */
const rowText=node=>typeof node==='string' ? node : node?.type==='Button' ? node.props.label : (node?.children ?? []).map(rowText).join(node?.type==='Box' ? '\n' : '');
export const renderedText=async mounted=>rowText(await mounted.drawn());

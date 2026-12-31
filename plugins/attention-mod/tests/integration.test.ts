import {test,expect} from 'claude-code/testing';
import {host,begin,prompt,append,paneTarget,renderedText} from './fixtures.js';
/** Props of every bordered Box in a drawn pane, in tree order. */
const borderedBoxes=async pane=>{
  const found=[];
  const walk=node=>{ if(node && typeof node==='object'){ if(node.type==='Box' && node.props?.borderStyle) found.push(node.props); (node.children??[]).forEach(walk); } };
  walk(await pane.drawn());
  return found;
};
/** Every Text node in a drawn pane, at any depth, in tree order. */
const allTexts=async pane=>{
  const found=[];
  const walk=node=>{ if(node && typeof node==='object'){ if(node.type==='Text') found.push(node); (node.children??[]).forEach(walk); } };
  walk(await pane.drawn());
  return found;
};
/** The top-level row Text whose bold label span reads exactly `label`. */
const rowByLabel=(rows,label)=>rows.find(row=>row.type==='Text' && (row.children??[]).some(c=>c?.props?.bold && c.children?.[0]===label));
/** The first Text node whose own (string) children include `text`, at any depth. */
const textByContent=(texts,text)=>texts.find(t=>(t.children??[]).includes(text));

test('whole JSON fence is displayed, while prose-wrapped updates preserve the previous summary',async($,on)=>{
  let count=0;
  const h=host(on,{model:e=>{
    const data=JSON.parse(e.prompt);
    const fenced='```json\n'+JSON.stringify({goal:{text:'修正登入',sources:[data.goalSource]},context:null,evidence:null})+'\n```';
    return {value:{isAnswered:true,text:++count===1?fenced:'Explanation\n'+fenced,usage:{}}};
  }});
  await begin($);
  await prompt($,'修正登入');
  await h.clock.advance(1000);
  const pane=await $.ui.mount(paneTarget());
  expect(await renderedText(pane)).toContain('目標：修正登入');
  await append($,'update','new fixture');
  await h.clock.advance(60000);
  expect(await renderedText(pane)).toContain('目標：修正登入');
  expect(await renderedText(pane)).toContain('摘要更新失敗');
  expect(await renderedText(pane)).toContain('脈絡與證據更新：1 分 0 秒前');
});

test('slow background model does not block tools, or overwrite current action with old context',async($,on)=>{
  let answer;
  const h=host(on,{model:e=>new Promise(resolve=>{answer=()=>resolve({value:{isAnswered:true,text:JSON.stringify({goal:{text:'修正登入',sources:[JSON.parse(e.prompt).sources[0].id]},context:null,evidence:null}),usage:{}}});})});
  await begin($);
  await prompt($,'修正登入');
  await h.clock.advance(1000);
  expect(h.record.models.length).toBe(1);
  const result=await $.tool.call({tool:'Bash',command:'fixture',tool_use_id:'one'});
  expect(result).toEqual({result:'fixture-output'});
  await append($,'a1','Claude 懷疑 token 過期，尚未驗證');
  answer();
  await h.clock.settle();
  const pane=await $.ui.mount(paneTarget());
  expect(await renderedText(pane)).toContain('修正登入');
  expect(await renderedText(pane)).toContain('有新活動，摘要待更新');
  expect(await renderedText(pane)).not.toContain('正在執行');
  expect(h.record.models[0].request.model).toBe('haiku');
  expect(h.record.models[0].request.maxTokens).toBe(512);
  expect(h.record.models[0].request.timeoutMs).toBe(15000);
  expect(h.record.prompts.length).toBe(1);
  expect(h.record.opens[0].focus).toBe(undefined);
  expect(h.record.opens[0].rows).toBe(18);
});
// The test host has no `$.ui.close`, so a native × cannot be raised here. registration.test.ts and
// native-close.test.ts call the hook directly; that a real × reaches it was checked in an emulated terminal (docs/prototype-results.md, 0.9.4). The old bottom button was the one way in.
test('attention command opens without a main prompt',async($,on)=>{
  const h=host(on);
  await begin($);
  const initialPane=await $.ui.mount(paneTarget());
  await initialPane.unmount();
  await prompt($,'task');
  await h.clock.advance(1000);
  expect(h.record.opens.length).toBe(1);
  await $.command.run({command:'attention',args:'',origin:{kind:'composer'}});
  expect(h.record.opens.length).toBe(2);
  expect(h.record.prompts.length).toBe(1);
  expect(h.record.commands[0].immediate).toBe(true);
  for(const surface of ['terminal','desktop']) for(const placement of ['dock','inline']) {
    const pane=await $.ui.mount(paneTarget(surface,placement));
    expect(await renderedText(pane)).toContain('目標：');
    await pane.unmount();
  }
  const other=await $.ui.mount(paneTarget('terminal','dock','other'));
  expect(await renderedText(other)).toContain('native-component');
});
test('inline pane keeps the 0.2.0 rows, draws no borders, and colours the labels',async($,on)=>{
  host(on);
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  const [titleRow,tabs,rule,...rest]=(await pane.drawn()).children;
  expect(tabs.children.map(b=>b.props.hotkey)).toEqual(['1','2','3','4']);
  expect(titleRow.children[0]).toMatchObject({type:'Text',props:{bold:true},children:['你到底在忙什麼？ v0.10.0']});
  expect(titleRow.children[1]).toMatchObject({type:'Text',children:[' ']});
  expect(titleRow.children[2]).toMatchObject({type:'Button',props:{key:'toggle-collapse',label:'收起面板'}});
  expect(rule.children).toEqual(['─'.repeat(40)]);
  const labels=rest.filter(row=>row.type==='Text').flatMap(row=>(row.children??[]).filter(c=>c?.props?.bold)).map(c=>({text:c.children[0],color:c.props.color}));
  expect(labels).toEqual([{text:'目標：',color:'cyan'},{text:'脈絡：',color:'cyan'},{text:'動作：',color:undefined},{text:'證據：',color:'cyan'},{text:'需要你：',color:undefined},{text:'外部輸入：',color:'magenta'}]);
  expect((await borderedBoxes(pane)).length).toBe(0);
  expect(await renderedText(pane)).toContain('目標：目的尚不清楚');
  expect(await renderedText(pane)).toContain('外部輸入：尚無');
  expect(await renderedText(pane)).toContain('以下幾類 attention-mod 不接收，所以不會顯示：hook-context');
  // 0.2.0 row count (commit ed1c236, hooks/register.js) for this idle state:
  // title(1) + rule(1) + 5 fields(5) + inputs label line(1) + 0 input rows (none yet)
  // + inputs gap note(1, since 0.4.8) + blank line(1) + 0 notes (no snapshot/summary/error/lastEvent yet) + close button(1) = 11.
  // 0.4.0 added the feedback open button; 0.4.3 moves the toggle into the title row and drops the
  // bottom close button (native × closes the pane), so the count stayed 10 until the 0.4.8 gap note made it 11.
  const rows=(await pane.drawn()).children;
  // Task 4: the tab strip takes the row the feedback button used to end with, so the count stays 11.
  expect(rows.length).toBe(11);
  expect(findNode(await pane.drawn(),n=>n.props?.key==='open-feedback')).toBeUndefined();
  expect(findNode(await pane.drawn(),n=>n.props?.key==='close-attention')).toBeUndefined();
});
test('dock pane draws a bold title above three round sections coloured by meaning',async($,on)=>{
  host(on);
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','dock'));
  const boxes=await borderedBoxes(pane);
  expect(boxes.map(b=>b.borderStyle)).toEqual(['round','round','round']);
  expect(boxes.map(b=>b.borderColor)).toEqual(['cyan',undefined,'magenta']);
  const text=await renderedText(pane);
  for(const header of ['摘要','即時','外部輸入']) expect(text).toContain(header);
  // Brackets are reserved for pressable things (the host Button draws them); section titles stay plain.
  for(const header of ['[ 摘要 ]','[ 即時 ]','[ 外部輸入 ]']) expect(text).not.toContain(header);
  expect(text).toContain('收起面板');
  expect(text).toContain('以下幾類 attention-mod 不接收，所以不會顯示：hook-context');
  // A lone dock pane has no tab strip, so the pane frame shows no title; the body must carry it.
  const [titleRow]=(await pane.drawn()).children;
  expect(titleRow.children[0]).toMatchObject({type:'Text',props:{bold:true},children:['你到底在忙什麼？ v0.10.0']});
  expect(titleRow.children[1]).toMatchObject({type:'Text',children:[' ']});
  expect(titleRow.children[2]).toMatchObject({type:'Button',props:{key:'toggle-collapse',label:'收起面板'}});
});
test('dock live border is green while a tool runs, yellow while a question waits, default after',async($,on)=>{
  let finish;
  const h=host(on,{tool:()=>new Promise(r=>{finish=()=>r({result:'answer'});})});
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','dock'));
  const liveColor=async()=>(await borderedBoxes(pane))[1].borderColor;
  const pending=$.tool.call({tool:'AskUserQuestion',questions:[],tool_use_id:'q'});
  await h.clock.settle();
  expect(await liveColor()).toBe('green');
  const question=await $.ui.mount({plugin:'attention-mod',surface:'terminal',component:'AskUserQuestion',requestId:'q',props:{tool:'AskUserQuestion',questions:[]}});
  await h.clock.advance(1000);
  expect(await liveColor()).toBe('yellow');
  finish();
  await pending;
  await h.clock.advance(1000);
  expect(await liveColor()).toBe(undefined);
  await question.unmount();
});
test('dock and inline show the same field values',async($,on)=>{
  host(on);
  await begin($);
  await prompt($,'修正登入');
  const dockPane=await $.ui.mount(paneTarget('terminal','dock'));
  const dock=await renderedText(dockPane);
  // The test kit allows one live mount per surface and requestId, so the dock goes before the inline mount.
  await dockPane.unmount();
  const inline=await renderedText(await $.ui.mount(paneTarget('terminal','inline')));
  for(const value of ['目標：','脈絡：','動作：','證據：','需要你：','外部輸入','目的尚不清楚','尚無摘要','本回合進行中','目前沒有待回覆訊號']) {
    expect(dock).toContain(value);
    expect(inline).toContain(value);
  }
});
test('inline dot and label turn green while a tool runs',async($,on)=>{
  const h=host(on,{tool:()=>new Promise(()=>{})});
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  $.tool.call({tool:'Bash',command:'fixture',tool_use_id:'t'});
  await h.clock.settle();
  const rows=(await pane.drawn()).children;
  const actionRow=rowByLabel(rows,'動作：');
  const [dot,label]=actionRow.children;
  expect(dot).toMatchObject({type:'Text',props:{color:'green'},children:['● ']});
  expect(label).toMatchObject({type:'Text',props:{bold:true,color:'green'},children:['動作：']});
});
test('inline dot and label turn yellow while a question waits',async($,on)=>{
  const h=host(on,{tool:()=>new Promise(()=>{})});
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  const pending=$.tool.call({tool:'AskUserQuestion',questions:[],tool_use_id:'q'});
  await h.clock.settle();
  const question=await $.ui.mount({plugin:'attention-mod',surface:'terminal',component:'AskUserQuestion',requestId:'q',props:{tool:'AskUserQuestion',questions:[]}});
  await h.clock.advance(1000);
  const rows=(await pane.drawn()).children;
  const needsRow=rowByLabel(rows,'需要你：');
  const [dot,label]=needsRow.children;
  expect(dot).toMatchObject({type:'Text',props:{color:'yellow'},children:['● ']});
  expect(label).toMatchObject({type:'Text',props:{bold:true,color:'yellow'},children:['需要你：']});
  await question.unmount();
  void pending;
});
test('dock and inline both show the failure note in red',async($,on)=>{
  const h=host(on,{model:()=>{throw new Error('model unavailable');}});
  await begin($);
  await prompt($,'修正登入');
  await h.clock.advance(1000);
  const dockPane=await $.ui.mount(paneTarget('terminal','dock'));
  const dockFailNote=textByContent(await allTexts(dockPane),'摘要更新失敗');
  expect(dockFailNote.props.color).toBe('red');
  // The test kit allows one live mount per surface and requestId, so the dock goes before the inline mount.
  await dockPane.unmount();
  const inlinePane=await $.ui.mount(paneTarget('terminal','inline'));
  const inlineFailNote=textByContent(await allTexts(inlinePane),'摘要更新失敗');
  expect(inlineFailNote.props.color).toBe('red');
});
test('inline footer meta is dim while a successful summary keeps its field colours',async($,on)=>{
  const h=host(on,{model:e=>({value:{isAnswered:true,text:JSON.stringify({goal:{text:'修正登入',sources:[JSON.parse(e.prompt).sources[0].id]},context:null,evidence:null}),usage:{}}})});
  await begin($);
  await prompt($,'修正登入');
  await h.clock.advance(1000);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  const texts=await allTexts(pane);
  const metaNote=texts.find(t=>(t.children??[]).some(c=>typeof c==='string' && c.startsWith('脈絡與證據更新')));
  const goalLabel=textByContent(texts,'目標：');
  expect(metaNote.props.dimColor).toBe(true);
  expect(goalLabel.props.dimColor).toBe(undefined);
  expect(goalLabel.props.color).toBe('cyan');
});

const findNode=(node,pred)=>{
  if(!node || typeof node!=='object') return undefined;
  if(pred(node)) return node;
  for(const child of node.children??[]){ const hit=findNode(child,pred); if(hit) return hit; }
  return undefined;
};

const TO='colleague@example.com';
const copies=[];
const hostWithCopy=on=>{ const h=host(on); on('ui.copy',($,e)=>{copies.push(e.text);return {value:{isCopied:true}};}); return h; };

for(const surface of ['terminal','desktop'] as const){
  test(`feedback form builds a prefilled Teams link on ${surface}`,{options:{feedbackRecipient:TO}},async($,on)=>{
    copies.length=0;
    const h=hostWithCopy(on);
    await begin($);
    const pane=await $.ui.mount(paneTarget(surface,'inline'));
    await pane.press({key:'page-2'});
    expect(await renderedText(pane)).toContain('回饋');
    expect(findNode(await pane.drawn(),n=>n.type==='Input')).toBeUndefined();

    await pane.press({key:'open-feedback'});
    expect(findNode(await pane.drawn(),n=>n.type==='Input')).toBeDefined();
    expect(await renderedText(pane)).not.toContain('尚未設定回饋收件人');
    expect(await renderedText(pane)).not.toContain('設定步驟');

    // Empty submit warns and makes no link.
    await pane.input({key:'attention-feedback',text:'   ',kind:'submit'});
    expect(await renderedText(pane)).toContain('請先輸入內容');
    expect(findNode(await pane.drawn(),n=>n.type==='Link')).toBeUndefined();

    await pane.input({key:'attention-feedback',text:'idea: 想要快捷鍵',kind:'submit'});
    const link=findNode(await pane.drawn(),n=>n.type==='Link');
    const url=new URL(link.props.href);
    expect(url.origin+url.pathname).toBe('https://teams.microsoft.com/l/chat/0/0');
    expect(url.searchParams.get('users')).toBe(TO);
    expect(url.searchParams.get('message')).toBe('[attention-mod 建議] 想要快捷鍵');

    // The copy button hands over the plain text, not the encoded link.
    await pane.press({key:'copy-feedback'});
    expect(copies).toEqual(['[attention-mod 建議] 想要快捷鍵']);
    expect(await renderedText(pane)).toContain('已複製');

    // Editing drops the stale link; cancel closes the form without touching the session.
    await pane.input({key:'attention-feedback',text:'idea: 想要快捷鍵，另外',kind:'change'});
    expect(findNode(await pane.drawn(),n=>n.type==='Link')).toBeUndefined();
    await pane.press({key:'close-feedback'});
    expect(findNode(await pane.drawn(),n=>n.type==='Input')).toBeUndefined();
    expect(h.record.prompts).toEqual([]);
    expect(h.record.models).toEqual([]);
  });
}

test('without a recipient the form says so, draws no link, and still offers the text to copy',async($,on)=>{
  copies.length=0;
  hostWithCopy(on);
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'page-2'});
  await pane.press({key:'open-feedback'});
  const shown=await renderedText(pane);
  expect(shown).toContain('尚未設定回饋收件人');
  expect(shown).toContain('/config');
  expect(shown).toContain('tom_wang');
  expect(shown).toContain('複製內容');
  expect(shown).not.toContain('不是單一合法 email');
  await pane.input({key:'attention-feedback',text:'bug: 面板閃爍',kind:'submit'});
  expect(findNode(await pane.drawn(),n=>n.type==='Link')).toBeUndefined();
  await pane.press({key:'copy-feedback'});
  // Same labelled text a recipient would get, not the raw prefix.
  expect(copies).toEqual(['[attention-mod 問題] 面板閃爍']);
});

test('a category prefix alone counts as empty feedback, with or without a recipient',{options:{feedbackRecipient:TO}},async($,on)=>{
  hostWithCopy(on);
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'page-2'});
  await pane.press({key:'open-feedback'});
  await pane.input({key:'attention-feedback',text:'bug:',kind:'submit'});
  expect(await renderedText(pane)).toContain('請先輸入內容');
  expect(findNode(await pane.drawn(),n=>n.type==='Link')).toBeUndefined();
  expect(findNode(await pane.drawn(),n=>n.props?.key==='copy-feedback')).toBeUndefined();
});

test('an invalid recipient builds no link and says the value is wrong, not missing',{options:{feedbackRecipient:'a@b.c&message=x'}},async($,on)=>{
  hostWithCopy(on);
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'page-2'});
  await pane.press({key:'open-feedback'});
  await pane.input({key:'attention-feedback',text:'bug: x',kind:'submit'});
  const shown=await renderedText(pane);
  expect(shown).toContain('不是單一合法 email');
  expect(shown).toContain('/config');
  expect(shown).not.toContain('尚未設定回饋收件人');
  expect(findNode(await pane.drawn(),n=>n.type==='Link')).toBeUndefined();
});

test('feedback draft and link are cleared when the session is cleared',{options:{feedbackRecipient:TO}},async($,on)=>{
  host(on);
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'page-2'});
  await pane.press({key:'open-feedback'});
  await pane.input({key:'attention-feedback',text:'bug: 還沒送出',kind:'submit'});
  expect(findNode(await pane.drawn(),n=>n.type==='Link')).toBeDefined();

  await $.session.end({reason:'clear',sessionId:'session-one',resume:{}});

  expect(findNode(await pane.drawn(),n=>n.type==='Input')).toBeUndefined();
  expect(findNode(await pane.drawn(),n=>n.type==='Link')).toBeUndefined();
  await pane.press({key:'open-feedback'});
  expect(findNode(await pane.drawn(),n=>n.type==='Input').props.value).toBe('');
});

test('the inline toggle folds the pane to a title and one status line, and expands it again',async($,on)=>{
  const h=host(on);
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  expect(await renderedText(pane)).toContain('目標：');
  await pane.press({key:'toggle-collapse'});
  const collapsed=await renderedText(pane);
  expect(collapsed).toContain('你到底在忙什麼？ v0.10.0');
  expect(collapsed).toContain('展開面板');
  for(const hidden of ['目標：','外部輸入','需要你：','動作：','/attention']) expect(collapsed).not.toContain(hidden);
  expect(findNode(await pane.drawn(),n=>n.props?.key==='open-feedback')).toBeUndefined();
  expect((await pane.drawn()).children.length).toBe(2);
  // Inline can shrink its own frame, so folding neither closes the pane nor pins a status line.
  expect(h.record.closes).toEqual([]);
  expect(h.record.statuses).toEqual([]);
  await pane.press({key:'toggle-collapse'});
  expect(await renderedText(pane)).toContain('目標：');
  expect(await renderedText(pane)).toContain('收起面板');
});
test('the dock cannot shrink, so its toggle closes the pane and pins a one-line status instead',async($,on)=>{
  const h=host(on);
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','dock'));
  await h.clock.advance(1000);
  await pane.press({key:'toggle-collapse'});
  expect(h.record.closes).toEqual(['attention-mod']);
  // Nothing draws the status line here, so the plain-text stand-in appears after two ticks.
  expect(h.record.statuses).toEqual([]);
  await h.clock.advance(2000);
  // The host already prefixes the line with the plugin name, so repeating it only costs width.
  expect(h.record.statuses.at(-1)).toBe('claude-haiku-5-5 | feat-x | /attention 打開面板');
  // Closed like a native ×: later updates must not reopen it.
  await prompt($,'task');
  await h.clock.advance(1000);
  expect(h.record.opens.length).toBe(1);
  expect(h.record.statuses.at(-1)).toContain('/attention 打開面板');
});
test('the pinned status follows the state and swaps to the wait that needs the user',async($,on)=>{
  const h=host(on,{tool:()=>new Promise(()=>{})});
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','dock'));
  await pane.press({key:'toggle-collapse'});
  void $.tool.call({tool:'Bash',command:'ls',tool_use_id:'b'});
  await h.clock.advance(2000);
  // A running tool is not a wait, so the row says nothing about needing the person.
  expect(h.record.statuses.at(-1)).not.toContain('需要你');
  void $.tool.call({tool:'AskUserQuestion',questions:[],tool_use_id:'q'});
  await h.clock.settle();
  const question=await $.ui.mount({plugin:'attention-mod',surface:'terminal',component:'AskUserQuestion',requestId:'q',props:{tool:'AskUserQuestion',questions:[]}});
  await h.clock.advance(1000);
  expect(h.record.statuses.at(-1)).toContain('需要你：有問題等你回答');
  await question.unmount();
});
test('/attention brings a parked dock pane back and clears the status line',async($,on)=>{
  const h=host(on);
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','dock'));
  await pane.press({key:'toggle-collapse'});
  await h.clock.advance(2000);
  await $.command.run({command:'attention',args:'',origin:{kind:'composer'}});
  expect(h.record.opens.length).toBe(2);
  expect(h.record.statuses.some(text=>text!==undefined)).toBe(true);
  expect(h.record.statuses.at(-1)).toBeUndefined();
  const before=h.record.statuses.length;
  await h.clock.advance(2000);
  expect(h.record.statuses.length).toBe(before);
});
test('a parked status line is pinned again after a session clear',async($,on)=>{
  const h=host(on);
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','dock'));
  await pane.press({key:'toggle-collapse'});
  await $.session.end({reason:'clear',sessionId:'session-one',resume:{}});
  h.setSession('session-two');
  await h.clock.advance(3000);
  expect(h.record.statuses.at(-1)).toContain('/attention 打開面板');
});
test('a dock pane ignores the inline fold, since folding would only leave a tall empty frame',async($,on)=>{
  host(on);
  await begin($);
  const inline=await $.ui.mount(paneTarget('terminal','inline'));
  await inline.press({key:'toggle-collapse'});
  await inline.unmount();
  const dock=await $.ui.mount(paneTarget('terminal','dock'));
  const shown=await renderedText(dock);
  expect(shown).toContain('摘要');
  expect(shown).not.toContain('[ 摘要 ]');
  expect(shown).toContain('收起面板');
});
test('a collapsed pane still surfaces a pending question as the need-you line',async($,on)=>{
  const h=host(on,{tool:()=>new Promise(()=>{})});
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'toggle-collapse'});
  void $.tool.call({tool:'AskUserQuestion',questions:[],tool_use_id:'q'});
  await h.clock.settle();
  const question=await $.ui.mount({plugin:'attention-mod',surface:'terminal',component:'AskUserQuestion',requestId:'q',props:{tool:'AskUserQuestion',questions:[]}});
  await h.clock.advance(1000);
  const shown=await renderedText(pane);
  expect(shown).toContain('需要你：有問題等你回答');
  expect(shown).not.toContain('動作：');
  expect(shown).not.toContain('/attention');
  await question.unmount();
});
test('collapsed state survives a session clear and returns to expanded only on reload',async($,on)=>{
  host(on);
  await begin($);
  const pane=await $.ui.mount(paneTarget('terminal','inline'));
  await pane.press({key:'toggle-collapse'});
  await $.session.end({reason:'clear',sessionId:'session-one',resume:{}});
  expect(await renderedText(pane)).toContain('展開面板');
  expect(await renderedText(pane)).not.toContain('目標：');
});

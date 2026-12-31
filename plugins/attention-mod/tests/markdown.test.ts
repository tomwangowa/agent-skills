import {test,expect} from 'claude-code/testing';
import {layoutRequest,acceptedLayout,keepsContent} from '../hooks/markdown.js';

const answered=(text,output_tokens=1)=>({isAnswered:true,text,usage:{output_tokens}});

const same={
  'headings, lists, numbers, quotes and task boxes in front of a line':['a\nb\nc\nd\ne','# a\n- b\n1. c\n> d\n- [ ] e'],
  'another order':['a\nb','b\na'],
  'added headings, even one that repeats a line':['a\nb','# Title\n\n# a\n- a\n- b'],
  'bold and italic':['pay 3000 today','- **pay** *3000* __today__'],
  'bold between Chinese characters':['預算三千元整','預算**三千元**整'],
  'bold and italic at once':['a b','***a*** b'],
  'marks the note already had':['# a\n* b\n**c**','- a\n- b\n- c'],
  'spaces and blank lines':['a  b\n\n\nc','a b\nc'],
  'Windows line ends':['a\r\nb','- a\n- b'],
  'bold next to a number or a Latin word':['預算3000元\nAmy確認','- **預算**3000元\n- Amy**確認**'],
  'marks typed without a space before Chinese':['1.買菜\n-買米\n#待辦\n[ ]洗碗','1. 買菜\n- 買米\n# 待辦\n- [ ] 洗碗'],
  'a checked box that stays checked, and an empty one added or left out':['[x] pay\n[X] call\nwrite\n[ ] read','- [x] pay\n- [x] call\n- [ ] write\n- read'],
  'a code block with a heading added outside it':['```sh\n# install\nnpm i\n```','# 安裝\n\n```sh\n# install\nnpm i\n```'],
  'a code block of the note':['```sh\nnpm test\n```','```sh\nnpm test\n```'],
};
for(const [what,[note,layout]] of Object.entries(same)) test(`the layout keeps the note: ${what}`,()=>{ expect(keepsContent(note,layout)).toBe(true); });

const changed={
  'a missing line':['a\nb','- a'],
  'a line given once instead of twice':['a\na','- a'],
  'a line given twice instead of once':['a','- a\n- a'],
  'two lines joined':['a\nb','- a b'],
  'an added sentence':['a','- a\nDone.'],
  'an added rule':['a\nb','a\n---\nb'],
  'a negative number that lost its sign':['-5','5'],
  'a product that lost its signs':['2*3*4','234'],
  'a power that lost its signs':['2**3**4','234'],
  'a name that lost its underscores':['foo_bar_baz','foobarbaz'],
  'a dunder name inside a word':['a__init__b','ainitb'],
  'a comparison that lost its sign':['>5 度','5 度'],
  'a task that became done':['[ ] pay','- [x] pay'],
  'a done task that became open':['- [x] pay','- [ ] pay'],
  'a done task that lost its box':['[x] pay','- pay'],
  'a plain line that became a done task':['付款','- [x] 付款'],
  'a comment added to a code block':['```sh\nnpm i\n```','```sh\n# install first\nnpm i\n```'],
  'a comment in a code block that became a command':['```sh\n# rm -rf build\n```','```sh\nrm -rf build\n```'],
  'a diff whose signs were swapped':['```diff\n- old\n+ new\n```','```diff\n+ old\n- new\n```'],
  'a file name that lost its underscores':['報告_草稿_最終.docx','報告草稿最終.docx'],
  'a negative Chinese number that lost its sign':['-五度','五度'],
  'a changed word':['Amy 確認','Amy 已確認'],
  'text struck through':['buy milk','- ~~buy milk~~'],
  'a file pattern that lost its star':['*.js and *.ts','.js and .ts'],
};
for(const [what,[note,layout]] of Object.entries(changed)) test(`the layout is refused: ${what}`,()=>{ expect(keepsContent(note,layout)).toBe(false); });

test('a fence around the whole reply goes, one that belongs to the note stays',()=>{
  expect(acceptedLayout('a\nb',answered('```\n- a\n- b\n```'),100)).toBe('- a\n- b');
  expect(acceptedLayout('```\na\n```',answered('```\na\n```'),100)).toBe('```\na\n```');
  expect(acceptedLayout('```\na\n```',answered('````markdown\n```\na\n```\n````'),100)).toBe('```\na\n```');
  expect(acceptedLayout('a',answered('Here:\n```\n- a\n```'),100)).toBeNull();
});

test('a reply that used every token it had is cut short, whatever it holds',()=>{
  expect(acceptedLayout('a',answered('- a',100),100)).toBeNull();
  expect(acceptedLayout('a',answered('- a',99),100)).toBe('- a');
  expect(acceptedLayout('a',{isAnswered:false,reason:'aborted',usage:{}},100)).toBeNull();
});

test('the longest note stays within what one reply may ask for',()=>{
  // What haiku spent on a note of this size, thinking included, must not read as a reply cut short.
  const short='字'.repeat(140);
  expect(acceptedLayout(short,answered(`- ${short}`,3353),layoutRequest(short).maxTokens)).toBe(`- ${short}`);
  const {maxTokens,timeoutMs}=layoutRequest('字'.repeat(32768));
  expect(maxTokens).toBe(64000);
  expect(timeoutMs).toBeLessThanOrEqual(600000);
});

test('a long line of stars is checked without delay',()=>{
  const started=Date.now();
  keepsContent('*a '.repeat(8000),'*a '.repeat(8000));
  keepsContent('_'.repeat(30000),'*'.repeat(30000));
  expect(Date.now()-started).toBeLessThan(1000);
});

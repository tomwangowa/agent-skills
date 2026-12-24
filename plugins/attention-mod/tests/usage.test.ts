import {test, expect} from 'claude-code/testing';
import {contextFill, shortModel, EMPTY_TOKENS, addUsage, formatTokens, formatContext, modeLabel, PERMISSION_HELP, percentLeft, quotaTone, formatCost} from '../hooks/usage.js';

test('token counts add up and a missing usage changes nothing', () => {
  const step = {input_tokens:10, output_tokens:2, cache_read_input_tokens:300, cache_creation_input_tokens:4, model:'m'};
  const once = addUsage(EMPTY_TOKENS, step);
  expect(addUsage(once, step)).toEqual({input:20, output:4, cacheRead:600, cacheWrite:8});
  expect(addUsage(once, null)).toBe(once);
  expect(addUsage(once, undefined)).toBe(once);
  expect(EMPTY_TOKENS).toEqual({input:0, output:0, cacheRead:0, cacheWrite:0});
});

test('token counts are shortened', () => {
  expect([999,1000,1234,24123,999999,1500000].map(formatTokens)).toEqual(['999','1k','1.2k','24k','1M','1.5M']);
});

test('context says percent and size, or 未知 when the host has no reading', () => {
  expect(formatContext({percent:12, tokens:24000, window:200000})).toBe('12%（24k / 200k）');
  expect(formatContext({window:200000})).toBe('未知');
  expect(formatContext(null)).toBe('未知');
});

test('context is measured against the compaction window, as the status line measures it', () => {
  expect(contextFill({percent:18, tokens:184000, window:1000000, breakdown:{rawMaxTokens:400000}})).toEqual({percent:46, tokens:184000, window:400000});
  // Mid-turn the breakdown estimates what no response has counted yet; the status line does not.
  expect(contextFill({percent:11, tokens:105000, window:1000000, breakdown:{rawMaxTokens:200000, totalTokens:119482, percentage:60}}).percent).toBe(53);
  // Past the window the status line stops at 100.
  expect(contextFill({percent:13, tokens:130000, window:1000000, breakdown:{rawMaxTokens:100000}}).percent).toBe(100);
  // Rounded here, so the colour is picked from the number on screen.
  expect(contextFill({percent:32, tokens:318400, window:1000000, breakdown:{rawMaxTokens:400000}}).percent).toBe(80);
});

test('the short model name is the host label, and only for the model it was read with', () => {
  const opus = {id:'claude-opus-5-6', label:'Opus 5.6'};
  expect(shortModel('claude-opus-5-6', opus)).toBe('Opus 5.6');
  // Just switched: the label still belongs to the model before.
  expect(shortModel('claude-haiku-5-5', opus)).toBe('claude-haiku-5-5');
  // No label for a model Claude Code does not know, and the maker stays in its name.
  expect(shortModel('gpt-5.2-codex', {id:'gpt-5.2-codex', label:undefined})).toBe('gpt-5.2-codex');
  for (const label of ['', '  ', 5]) expect(shortModel('claude-opus-5-6', {id:'claude-opus-5-6', label})).toBe('claude-opus-5-6');
  expect(shortModel('claude-opus-5-6', null)).toBe('claude-opus-5-6');
  expect(shortModel(null, opus)).toBe(null);
});

test('context stays unread before the first response, though the breakdown already estimates one', () => {
  const fill = contextFill({window:1000000, breakdown:{rawMaxTokens:400000, totalTokens:18040, percentage:5}});
  expect(fill.percent).toBe(undefined);
  expect(formatContext(fill)).toBe('未知');
  expect(contextFill(undefined)).toBe(null);
});

test('without a usable compaction window the host reading is kept', () => {
  for (const breakdown of [undefined, {}, {rawMaxTokens:0}, {rawMaxTokens:NaN}]) {
    expect(contextFill({percent:12, tokens:24000, window:200000, breakdown})).toEqual({percent:12, tokens:24000, window:200000});
  }
});

test('the default mode also shows the name the host displays for it', () => {
  expect(['default','plan',null].map(modeLabel)).toEqual(['default（Manual）','plan','未知']);
});

test('the permission help names the three ways to set the mode', () => {
  expect(PERMISSION_HELP.length).toBe(3);
  for (const word of ['Shift+Tab','permissions.defaultMode','--permission-mode']) expect(PERMISSION_HELP.join('\n')).toContain(word);
});

test('quota left never goes below zero and an unreadable figure stays unknown', () => {
  expect([3, 97.5, 120, NaN, undefined].map(percentLeft)).toEqual([97, 3, 0, null, null]);
});

test('quota left warns at 40 and turns red at 20', () => {
  expect([41, 40, 21, 20].map(quotaTone)).toEqual(['success', 'warning', 'warning', 'danger']);
});

test('a cost is marked as an estimate, and doubly so when a price is unknown', () => {
  expect([{usd:5.849}, {usd:5.849, hasUnknownPrice:true}, {usd:0}, {usd:0.001}, {}, null].map(formatCost)).toEqual(['~$5.85', '~$5.85?', null, null, null, null]);
});

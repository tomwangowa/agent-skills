import {test, expect} from 'claude-code/testing';
import {EMPTY_TOKENS, addUsage, formatTokens, formatContext, modeLabel, PERMISSION_HELP, percentLeft, quotaTone, formatCost} from '../hooks/usage.js';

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

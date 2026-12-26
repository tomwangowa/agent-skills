import {test, expect} from 'claude-code/testing';
import {register} from '../hooks/register.js';

// The kit refuses `$.ui.close` from a test, so the registered hooks run here against a plain `$`. The file holds one
// test because the module keeps its state for the whole file. That the host raises ui.close for a native × is not covered.
test('closing the panel by hand before the view is read keeps a late open view from opening it', async () => {
  const hooks = {};
  register((name, ...rest) => { hooks[name] ??= rest.at(-1); }, {});
  let deadline, answer;
  const held = new Promise(resolve => { answer = resolve; });
  const opens = [], stored = [];
  const $ = {
    session: {id: async () => 'session-one', messages: async () => [], cwd: async () => null, model: async () => 'claude-haiku-5-5', usage: async () => ({context: {}, rateLimits: []})},
    clock: {now: async () => 0, every: () => ({cancel() {}}), after: (ms, fn) => { deadline = fn; return {cancel() {}}; }},
    command: {register: async () => ({})},
    config: {list: async () => []},
    state: {get: async () => held, set: async (ref, value) => { stored.push(value); }},
    ui: {open: async e => { opens.push(e.id); }, invalidate() {}, status() {}},
  };
  const settle = () => new Promise(resolve => setTimeout(resolve, 0));
  const started = hooks['session.start']($, {isInteractive: true}, async () => ({}));
  await settle();
  deadline();
  await started;
  await hooks['ui.close']($, {id: 'attention-mod', origin: 'person'}, async () => 'closed');
  answer({value: {parked: false, closed: false, collapsed: false, page: 3}, version: 1});
  await settle();
  expect(opens).toEqual([]);
  expect(stored.at(-1)).toMatchObject({closed: true, page: 1});
});

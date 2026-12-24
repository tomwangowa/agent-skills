import {test, expect} from 'claude-code/testing';
import {INITIAL_UI, uiFrom} from '../hooks/ui-state.js';

test('a missing stored view reads as the initial one', () => {
  expect([undefined, null, 'text', 7].map(uiFrom)).toEqual([INITIAL_UI, INITIAL_UI, INITIAL_UI, INITIAL_UI]);
});

test('each field is checked on its own, so one bad value does not lose the others', () => {
  expect(uiFrom({parked:'yes', page:9, collapsed:true})).toEqual({...INITIAL_UI, collapsed:true});
  expect(uiFrom({parked:true, closed:1, collapsed:null, page:'2'})).toEqual({...INITIAL_UI, parked:true});
  expect([1, 4, 0, 5, 2.5].map(page => uiFrom({page}).page)).toEqual([1, 4, 1, 1, 1]);
});

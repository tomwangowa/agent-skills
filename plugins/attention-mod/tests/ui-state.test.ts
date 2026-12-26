import {test, expect} from 'claude-code/testing';
import {INITIAL_UI, startupView, uiFrom} from '../hooks/ui-state.js';

test('a missing stored view reads as the initial one', () => {
  expect([undefined, null, 'text', 7].map(uiFrom)).toEqual([INITIAL_UI, INITIAL_UI, INITIAL_UI, INITIAL_UI]);
});

test('each field is checked on its own, so one bad value does not lose the others', () => {
  expect(uiFrom({parked:'yes', page:9, collapsed:true})).toEqual({...INITIAL_UI, collapsed:true});
  expect(uiFrom({parked:true, closed:1, collapsed:null, page:'2'})).toEqual({...INITIAL_UI, parked:true});
  expect([1, 4, 0, 5, 2.5].map(page => uiFrom({page}).page)).toEqual([1, 4, 1, 1, 1]);
});

test('what a startup read of the view turns into', () => {
  const stored = {kind:'stored', value:{parked:true, page:2}};
  const shut = {...INITIAL_UI, closed:true};
  expect(startupView(stored, {late:false, rebound:false})).toEqual({parked:true, closed:false, collapsed:false, page:2});
  expect(startupView(stored, {late:true, rebound:true})).toEqual({parked:true, closed:false, collapsed:false, page:2});
  expect(startupView({kind:'none'}, {late:true, rebound:false})).toEqual(INITIAL_UI);
  // After /clear the stored view is gone, so "nothing stored" no longer means a new session.
  expect(startupView({kind:'none'}, {late:true, rebound:true})).toEqual(shut);
  expect(startupView({kind:'failed'}, {late:false, rebound:false})).toEqual(INITIAL_UI);
  expect(startupView({kind:'failed'}, {late:false, rebound:true})).toEqual(shut);
  expect(startupView({kind:'failed'}, {late:true, rebound:false})).toEqual(shut);
});

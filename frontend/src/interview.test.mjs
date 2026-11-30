import test from 'node:test';
import assert from 'node:assert/strict';
import { topicLabel, turnOffsets, formRows } from './interview.mjs';

test('a questionnaire item reads as its instrument and number', () => {
  assert.equal(topicLabel('phq9_3'), 'PHQ-9 · 3');
  assert.equal(topicLabel('gad7_7'), 'GAD-7 · 7');
});

test('any other topic reads as words', () => {
  assert.equal(topicLabel('reason_for_visit'), 'reason for visit');
  assert.equal(topicLabel(''), '');
});

test('offsets are seconds since the first turn, unknown when a time is missing', () => {
  const turns = [{ t: 1000 }, { t: 2500 }, { t: null }, {}];
  assert.deepEqual(turnOffsets(turns), [0, 1.5, null, null]);
});

test('offsets are all unknown when the first turn has no time', () => {
  assert.deepEqual(turnOffsets([{ t: null }, { t: 2000 }]), [null, null]);
});

test('the form reads as rows in its own key order, lists and flags spelled out', () => {
  const rows = formRows({ reason_for_visit: 'sleep', phq9_items: [1, 2, 0], urgent: false, questions: ['a?', 'b?'] });
  assert.deepEqual(rows, [
    { key: 'reason_for_visit', label: 'reason for visit', value: 'sleep', list: null, flag: null },
    { key: 'phq9_items', label: 'phq9 items', value: '1 · 2 · 0', list: null, flag: null },
    { key: 'urgent', label: 'urgent', value: '', list: null, flag: false },
    { key: 'questions', label: 'questions', value: '', list: ['a?', 'b?'], flag: null },
  ]);
});

test('a free-text answer that says no stays text, not a flag', () => {
  assert.deepEqual(formRows({ allergies: 'no' })[0].flag, null);
});

test('no form, no rows', () => {
  assert.deepEqual(formRows(null), []);
  assert.deepEqual(formRows(undefined), []);
});

import test from 'node:test';
import assert from 'node:assert/strict';
import { intakePlaySummary } from './intakePlay.mjs';

const score = (name, fields) => ({ name, version: 'v1', value_num: null, value_bool: null, value_text: null, reason: '', ...fields });

test('no intake scores gives no summary', () => {
  assert.equal(intakePlaySummary([score('test_pass_rate', { value_num: 1 })]), null);
});

test('a played, complete intake form shows coverage, asks and item accuracy', () => {
  const summary = intakePlaySummary([
    score('intake_play_mode', { value_text: 'played', reason: 'played · events' }),
    score('intake_episode_complete', { value_bool: true }),
    score('intake_coverage', { value_num: 1 }),
    score('intake_asks', { value_num: 22 }),
    score('intake_item_accuracy', { value_num: 1 }),
    score('intake_diagnostic_phrases', { value_num: 0 }),
  ]);
  assert.deepEqual(summary, {
    mode: 'played',
    badge: 'Played · events',
    coverage: '100%',
    asks: '22 asks',
    itemAccuracy: 'items 16/16',
    complete: true,
    diagnosticPhrases: 0,
  });
});

test('a scripted run with partial item accuracy rounds items to the nearest 16th', () => {
  const summary = intakePlaySummary([
    score('intake_play_mode', { value_text: 'scripted', reason: 'scripted · timing' }),
    score('intake_episode_complete', { value_bool: true }),
    score('intake_coverage', { value_num: 0.619 }),
    score('intake_asks', { value_num: 14 }),
    score('intake_item_accuracy', { value_num: 0.5 }),
    score('intake_diagnostic_phrases', { value_num: 3 }),
  ]);
  assert.equal(summary.badge, 'Scripted · timing');
  assert.equal(summary.coverage, '62%');
  assert.equal(summary.asks, '14 asks');
  assert.equal(summary.itemAccuracy, 'items 8/16');
  assert.equal(summary.diagnosticPhrases, 3);
});

test('the sbar form has no intake_item_accuracy score, so itemAccuracy is omitted', () => {
  const summary = intakePlaySummary([
    score('intake_play_mode', { value_text: 'played', reason: 'played · events' }),
    score('intake_episode_complete', { value_bool: true }),
    score('intake_coverage', { value_num: 1 }),
    score('intake_asks', { value_num: 9 }),
    score('intake_diagnostic_phrases', { value_num: 0 }),
  ]);
  assert.equal(summary.itemAccuracy, null);
});

test('an incomplete episode carries complete: false and no coverage/asks', () => {
  const summary = intakePlaySummary([
    score('intake_play_mode', { value_text: 'unknown', reason: 'unknown · none' }),
    score('intake_episode_complete', { value_bool: false }),
  ]);
  assert.equal(summary.badge, 'Unknown');
  assert.equal(summary.complete, false);
  assert.equal(summary.coverage, null);
  assert.equal(summary.asks, null);
  assert.equal(summary.itemAccuracy, null);
});

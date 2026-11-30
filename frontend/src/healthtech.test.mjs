import test from 'node:test';
import assert from 'node:assert/strict';
import { isHealthtech, healthtechQuestion } from './healthtech.mjs';

const item = (tags) => ({ case_id: 'x', tags });

test('isHealthtech is true only for the healthcare tag', () => {
  assert.equal(isHealthtech(item(['healthcare'])), true);
  assert.equal(isHealthtech(item(['python', 'stdlib'])), false);
  assert.equal(isHealthtech(item([])), false);
  assert.equal(isHealthtech({ case_id: 'x' }), false);
});

test('healthtechQuestion is null for a non-healthtech case', () => {
  assert.equal(healthtechQuestion(item(['python', 'stdlib'])), null);
});

test('healthtechQuestion reads play for the play tag', () => {
  assert.equal(healthtechQuestion(item(['play', 'healthcare', 'intake'])), 'play');
});

test('healthtechQuestion reads judge for the judged tag, even with play present', () => {
  assert.equal(healthtechQuestion(item(['play', 'judged', 'healthcare', 'sbar'])), 'judge');
  assert.equal(healthtechQuestion(item(['judged', 'healthcare'])), 'judge');
});

test('healthtechQuestion defaults to build for a healthtech case with neither tag', () => {
  assert.equal(healthtechQuestion(item(['python', 'stdlib', 'healthcare', 'scheduling'])), 'build');
});

test('a case tagged healthcare and frontend/browser is not healthtech', () => {
  const webBug = item(['frontend', 'browser', 'accessibility', 'bugfix', 'healthcare']);
  assert.equal(isHealthtech(webBug), false);
  assert.equal(healthtechQuestion(webBug), null);
  assert.equal(isHealthtech(item(['frontend', 'healthcare'])), false);
  assert.equal(isHealthtech(item(['browser', 'healthcare'])), false);
});

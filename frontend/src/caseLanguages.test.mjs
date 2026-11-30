import test from 'node:test';
import assert from 'node:assert/strict';
import {
  caseLanguages,
  defaultLanguage,
  languageFor,
  languageLabel,
  languageOverrides,
  offersLanguages
} from './caseLanguages.mjs';

// As the cases API returns them (ADR-0105): codes only, default first.
const T2 = { case_id: 'intake-play-t2', languages: ['es', 'en'] };
const T1 = { case_id: 'intake-play-t1', languages: ['en', 'es'] };
const PLAIN = { case_id: 'tetris-v2', languages: [] };
const OLD_API = { case_id: 'tetris-v2' };

test('the lab names its two languages in their own words, others by code', () => {
  assert.equal(languageLabel('es'), 'Español');
  assert.equal(languageLabel('en'), 'English');
  assert.equal(languageLabel('pt'), 'pt');
});

test('only a case with two or more languages offers the choice', () => {
  assert.equal(offersLanguages(T2), true);
  assert.equal(offersLanguages(PLAIN), false);
  assert.equal(offersLanguages(OLD_API), false);
  assert.equal(offersLanguages({ languages: ['es'] }), false);
  assert.equal(offersLanguages(undefined), false);
});

test('the default is the first language, in the order the case lists them', () => {
  assert.equal(defaultLanguage(T2), 'es');
  assert.equal(defaultLanguage(T1), 'en');
  assert.equal(defaultLanguage(PLAIN), '');
  assert.deepEqual(caseLanguages({ languages: ['es', '', 3, 'en'] }), ['es', 'en']);
});

test('a choice the new case does not offer falls back to its default', () => {
  assert.equal(languageFor(T2, 'en'), 'en');
  assert.equal(languageFor(T2, ''), 'es');
  assert.equal(languageFor(T2, 'fr'), 'es');
  // Never carried onto a case that runs in one language.
  assert.equal(languageFor(PLAIN, 'en'), '');
});

test('a case with one language sends nothing new; otherwise the chosen code', () => {
  assert.deepEqual(languageOverrides(PLAIN, 'en'), {});
  assert.deepEqual(languageOverrides(OLD_API, ''), {});
  assert.deepEqual(languageOverrides(T2, 'en'), { case_language: 'en' });
  // The default is sent spelled out: it is what the person picked.
  assert.deepEqual(languageOverrides(T2, ''), { case_language: 'es' });
});

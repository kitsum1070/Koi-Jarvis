// Merging of Chrome Web Speech results (mergeGoogleResults in index.html).
// Run: node --test tests/voiceclip/  (pytest runs it too, through test_page_js.py)
// New case from a bad Google result: copy the google_events=[...] list from log.txt;
// each inner list is one session's parts.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const html = fs.readFileSync(path.join(__dirname, '..', '..', 'src', 'openjarvis', 'voiceclip', 'web', 'index.html'), 'utf8');
const code = html.match(/\/\/ BEGIN mergeGoogleResults[^\n]*\n([\s\S]*?)\/\/ END mergeGoogleResults/)[1];
const mergeGoogleResults = new Function(code + '\nreturn mergeGoogleResults;')();
const merge = (parts) => mergeGoogleResults(parts).join(' ');
const times = (s, n) => Array(n).fill(s);

test('Android: cumulative stages with identical repeats (log 2026-10-14 23:16)', () => {
  const parts = [...times('聽日幫我send份notes嚟我要搵下wingforcement', 5), '聽日幫我send份notes嚟我要搵下wingforcement learning先考試'];
  assert.strictEqual(merge(parts), '聽日幫我send份notes嚟我要搵下wingforcement learning先考試');
});

test('Android: earlier words rewritten in the last stage (log 2026-10-14 23:33)', () => {
  const parts = [...times('in', 5), 'in tracible Miss', 'in tracible Miss no', ...times('in tracible Miss no program', 4),
    ...times('in tracible Miss no program soft', 5), 'in tracible Miss no program soft at in', 'intracible Miss no program soft at in'];
  assert.strictEqual(merge(parts), 'intracible Miss no program soft at in');
});

test('Android: utterance restarted at the end (log 2026-10-14 23:33)', () => {
  const parts = ['What', 'What the', ...times('What the f***', 8), 'What the f*** trade', ...times('What the f*** trade in', 4),
    ...times('What the f*** trade in tracable', 4), ...times('What the f*** trade in tracable means', 4),
    'What the f*** trade in tracable means no', ...times('What the f*** trade in tracable means no program', 4), 'what the'];
  assert.strictEqual(merge(parts), 'What the f*** trade in tracable means no program');
});

test('Android: a restart that grows past the earlier text replaces it', () => {
  assert.strictEqual(merge(['what the f*** trade', 'what the f*** trade in tracable means']), 'what the f*** trade in tracable means');
});

test('Android: Cantonese with a changed character mid-way', () => {
  assert.strictEqual(merge(['聽日幫我send份notes你', '聽日幫我send份notes嚟我要溫下']), '聽日幫我send份notes嚟我要溫下');
});

test('Android: case and punctuation changes', () => {
  assert.strictEqual(merge(['can you send me', 'Can you send me the notes?']), 'Can you send me the notes?');
});

test('Desktop: separate English segments are all kept', () => {
  assert.strictEqual(merge(['Hello there.', 'How are you today?']), 'Hello there. How are you today?');
});

test('Desktop: separate Cantonese segments are all kept', () => {
  assert.strictEqual(merge(['我今晚想食嘢', '你有冇興趣一齊去旺角嗰間餐廳']), '我今晚想食嘢 你有冇興趣一齊去旺角嗰間餐廳');
});

test('Desktop: segments sharing a short opening word are kept', () => {
  assert.strictEqual(merge(['我想去', '我今日好攰']), '我想去 我今日好攰');
});

test('Empty input', () => {
  assert.deepStrictEqual(mergeGoogleResults([]), []);
});

test('Android real events: repeated first word then sentence (log 2026-10-16 17:14:21)', () => {
  assert.strictEqual(merge([...times('Google', 8), 'Google mode再試多次嚟㗎']), 'Google mode再試多次嚟㗎');
});

test('Android real events: two sessions, the second empty (log 2026-10-16 17:14:35)', () => {
  assert.strictEqual(merge(['Google', 'Google mode嘅', 'Google', 'Google', 'Google', 'Google', 'Google mode嘅輸入好差']), 'Google mode嘅輸入好差');
  assert.deepStrictEqual(mergeGoogleResults([]), []);
});

test('Android real events: long English with many repeated stages (log 2026-10-16 17:15:06)', () => {
  const parts = ['undesable', 'undesable means', 'undesable means no', ...times('undesable means no program', 3),
    ...times('undesable means no program can', 4), ...times('undesable means no program can garnish', 2),
    'undesable means no program can garnish him to', ...times('undesable means no program can garnish him to hold', 2),
    ...times('undesable means no program can garnish him to hold with', 3), ...times('undesable means no program can garnish him to hold with a', 3),
    'undesable means no program can garnish him to hold with a co-op', 'undesable means no program can garnish him to hold with a co-op answer for every'];
  assert.strictEqual(merge(parts), 'undesable means no program can garnish him to hold with a co-op answer for every');
});

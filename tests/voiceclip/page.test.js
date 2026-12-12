// The phone page script must at least parse, so a typo never reaches the phone.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const html = fs.readFileSync(path.join(__dirname, '..', '..', 'src', 'openjarvis', 'voiceclip', 'web', 'index.html'), 'utf8');

test('every inline script parses', () => {
  const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
  assert.ok(scripts.length > 0);
  for (const code of scripts) assert.doesNotThrow(() => new Function(code));  // compiles, does not run
});

test('page version is set', () => {
  assert.match(html, /const PAGE_VERSION = '\d{4}-\d{2}-\d{2}[a-z]';/);
});

const tapCode = html.match(/\/\/ BEGIN isCleanTap[^\n]*\n([\s\S]*?)\/\/ END isCleanTap/)[1];
const isCleanTap = new Function(tapCode + '\nreturn isCleanTap;')();

test('pad: a quick tap without sliding sends the key', () => {
  assert.ok(isCleanTap(120, 3, false));
});

test('pad: brushing or scrolling across a key sends nothing', () => {
  assert.ok(!isCleanTap(150, 40, false));
});

test('pad: a finger resting on a key sends nothing', () => {
  assert.ok(!isCleanTap(1500, 2, false));
});

test('pad: releasing after a deliberate repeat does not send one extra key', () => {
  assert.ok(!isCleanTap(900, 0, true));
});

test('pad: shortcut keys are labelled by what they do, not as bare letters', () => {
  const pad = html.match(/<div id="pad">([\s\S]*?)<\/div>\s*\n\s*<div id="shade">/)[1];
  for (const m of pad.matchAll(/<button[^>]*data-mods="ctrl"[^>]*>([^<]*)<\/button>/g)) {
    assert.ok(!/^[A-Z]$/.test(m[1].trim()), `ctrl shortcut labelled "${m[1]}"`);
  }
});

const enterCode = html.match(/\/\/ BEGIN enterSends[^\n]*\n([\s\S]*?)\/\/ END enterSends/)[1];
const enterSends = new Function(enterCode + '\nreturn enterSends;')();

test('compose: the text box uses the phone keyboard and has a send key', () => {
  assert.match(html, /<textarea id="typed"[^>]*enterkeyhint="send"/);
  assert.match(html, /<button id="sendBtn"/);
  assert.match(html, /interactive-widget=resizes-content/);  // the keyboard shrinks the page instead of covering the pad
});

test('compose: Enter sends when the setting is on', () => {
  assert.ok(enterSends({ key: 'Enter', isComposing: false, shiftKey: false }, true));
});

test('compose: Enter is a newline when the setting is off', () => {
  assert.ok(!enterSends({ key: 'Enter', isComposing: false, shiftKey: false }, false));
});

test('compose: Enter while the IME is composing confirms the candidate, it does not send', () => {
  assert.ok(!enterSends({ key: 'Enter', isComposing: true, shiftKey: false }, true));
});

test('compose: Shift+Enter and other keys never send', () => {
  assert.ok(!enterSends({ key: 'Enter', isComposing: false, shiftKey: true }, true));
  assert.ok(!enterSends({ key: 'a', isComposing: false, shiftKey: false }, true));
});

// ---- security properties the audit relies on ----

test('page loads nothing from other sites and builds no HTML from strings', () => {
  assert.doesNotMatch(html, /(src|href)\s*=\s*["']https?:/i);
  assert.doesNotMatch(html, /\binnerHTML\b|\beval\s*\(|document\.write/);
});

test('a fresh install starts on the PC engine, so speech stays on the local network', () => {
  const migrate = html.match(/if \(!engine\) \{[\s\S]*?\n  \}/)[0];
  const run = (mode) => new Function('localStorage', 'let engine = null, langId = null;\n' + migrate + '\nreturn [engine, langId];')(
    { getItem: (k) => (k === 'mode' ? mode : null) });
  assert.deepStrictEqual(run(null), ['pc', 'yue']);
  assert.deepStrictEqual(run('auto'), ['pc', 'auto']);
  assert.deepStrictEqual(run('en-GB'), ['google', 'en']);
});

// ---- Ask Jarvis ----

const speechCode = html.match(/\/\/ BEGIN speechLang[^\n]*\n([\s\S]*?)\/\/ END speechLang/)[1];
const speechLang = new Function(speechCode + '\nreturn speechLang;')();

test('ask: a reply is read in the language it is written in', () => {
  assert.strictEqual(speechLang('聽日會好天，二十四度。'), 'zh-HK');
  assert.strictEqual(speechLang('Tomorrow will be sunny.'), 'en-GB');
  assert.strictEqual(speechLang('明日は晴れです。'), 'ja-JP');
  assert.strictEqual(speechLang('Python 係一種語言'), 'zh-HK');
});

test('ask: the toggle, the read-aloud setting and a new-conversation button exist', () => {
  assert.match(html, /<button id="askBtn"[^>]*aria-pressed="false"/);
  assert.match(html, /<input type="checkbox" id="speak">/);
  assert.match(html, /<button id="newChat"/);
});

test('ask: recorded speech is recognised without touching the PC before it goes to Jarvis', () => {
  assert.match(html, /if \(askMode\) \{[^\n]*\n\s*const r = await postJSON\('\/audio' \+ qs\('quiet=1'/);
  assert.match(html, /chatPost\('\/chat\/send' \+ qs\(/);
});

test('ask: recording stops any reply being read aloud', () => {
  const start = html.match(/function start\(\) \{[\s\S]*?\n  \}/)[0];
  assert.match(start, /stopSpeaking\(\)/);
});

test('ask: every error code from the server has a message', () => {
  const codes = ['jarvis_down', 'jarvis_auth', 'jarvis_timeout', 'jarvis_error', 'ask_off', 'busy', 'bad_folder', 'bad_target',
    'claude_off', 'claude_preparing', 'claude_unavailable', 'claude_start', 'claude_exit', 'claude_error', 'no_approval'];
  for (const code of codes) assert.match(html, new RegExp('\\b' + code + ':'));
});

const folderCode = html.match(/\/\/ BEGIN folderName[^\n]*\n([\s\S]*?)\/\/ END folderName/)[1];
const folderName = new Function(folderCode + '\nreturn folderName;')();

test('ask: the AI bar names a folder by its last part', () => {
  assert.strictEqual(folderName('D:\\projects\\OpenJarvis'), 'OpenJarvis');
  assert.strictEqual(folderName('D:\\projects\\OpenJarvis\\'), 'OpenJarvis');
  assert.strictEqual(folderName('/home/me/app'), 'app');
  assert.strictEqual(folderName('D:\\'), 'D:');
  assert.strictEqual(folderName(''), '');
});

const answersCode = html.match(/\/\/ BEGIN collectAnswers[^\n]*\n([\s\S]*?)\/\/ END collectAnswers/)[1];
const collectAnswers = new Function(answersCode + '\nreturn collectAnswers;')();

test('ask: answers to Claude questions join chosen options and typed text', () => {
  const qs = [{ question: 'Which colour?' }, { question: 'Which size?' }, { question: 'Skipped?' }];
  const answers = collectAnswers(qs, [new Set(['Red', 'Blue']), new Set()], ['', '  XL  ', '']);
  assert.deepStrictEqual(answers, { 'Which colour?': 'Red, Blue', 'Which size?': 'XL' });
  assert.deepStrictEqual(collectAnswers(qs, [], []), {});
});

test('ask: the picker offers both AIs and only safe permission modes', () => {
  assert.match(html, /<button id="kindJarvis">/);
  assert.match(html, /<button id="kindClaude">/);
  const modes = [...html.matchAll(/<div class="seg" id="claudeMode"[^>]*>([\s\S]*?)<\/div>/g)][0][1];
  assert.deepStrictEqual([...modes.matchAll(/data-v="([^"]*)"/g)].map(m => m[1]), ['default', 'acceptEdits', 'plan']);
});

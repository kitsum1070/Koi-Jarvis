/**
 * Drives the real app with nothing on the screen (hidden.cjs) and saves
 * screenshots to %TEMP%.
 *
 *   node scripts/drive.cjs [message ...]
 *
 * By default the buddy talks to scripts/mock-jarvis.cjs on a spare port; set
 * OPENJARVIS_URL to drive it against a test server instead (never the one on port 8000). Audio is
 * muted (--mute-audio) and a throwaway profile folder keeps your settings
 * untouched. Set BUDDY_SHOT to also save the first reply to that path.
 *
 *   node scripts/drive.cjs --lyrics
 *
 * Screenshots the lyrics beside her (the island in her slot) in eight layouts
 * (buddy-lyrics-*.png) against the mock's song, and checks that they never
 * cover her face or the bubble. scripts/lyrics-looks.cjs covers every design.
 */
const { electron } = require('./hidden.cjs');
const { mkdtempSync, rmSync, copyFileSync, writeFileSync } = require('node:fs');
const { join } = require('node:path');
const { tmpdir } = require('node:os');
const { createMock } = require('./mock-jarvis.cjs');

/** Clicks her gear and returns the settings window's page once the panel is drawn. */
async function openSettings(app, page) {
  await page.click('.gear', { force: true });
  for (let i = 0; i < 100; i++) {
    const settings = app.windows().find((w) => w.url().endsWith('#settings'));
    if (settings) {
      await settings.waitForSelector('.settings');
      return settings;
    }
    await page.waitForTimeout(100);
  }
  throw new Error('The settings window did not open.');
}

const LONG_LINE =
  'A line long enough that it cannot fit on one row of the strip and has to wrap onto a second row';

/** One launch of the buddy with her put at `position` (null: the default corner). */
async function lyricsCase(url, name, { position = null, theme = 'light', song = {}, act } = {}) {
  const profile = mkdtempSync(join(tmpdir(), 'buddy-profile-'));
  writeFileSync(
    join(profile, 'settings.json'),
    JSON.stringify({
      settingsVersion: 3,
      position,
      theme,
      jarvisUrl: url,
      lyricsLook: { design: 'island', islandPlace: 'her' },
    }),
  );
  await fetch(`${url}/mock/lyrics`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({
      lines: [{ startMs: 0, endMs: 600000, text: 'Quiet lantern on the sill' }],
      lang: 'en',
      positionMs: 2000,
      status: 'playing',
      ...song,
    }),
  });
  const app = await electron.launch({
    args: ['.', '--mute-audio'],
    cwd: join(__dirname, '..'),
    env: { ...process.env, OPENJARVIS_URL: url, BUDDY_USER_DATA: profile },
  });
  try {
    const page = await app.firstWindow();
    await page.waitForSelector('.sprite');
    await page.waitForSelector('.ly-her .ly-surface', { timeout: 10_000 });
    if (act) await act(page);
    await page.waitForTimeout(700);
    const boxes = await page.evaluate(() => {
      const box = (sel) => {
        const el = document.querySelector(sel);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
      };
      const strip = document.querySelector('.ly-her');
      return {
        view: { width: innerWidth, height: innerHeight },
        face: box('.sprite-row'),
        strip: box('.ly-island'),
        line: box('.ly-her .ly-surface'),
        bubble: document.querySelector('.bubble.show') ? box('.bubble.show') : null,
        stripOpacity: strip ? getComputedStyle(strip).opacity : null,
        text: document.querySelector('.ly-pill-text')?.textContent ?? '',
      };
    });
    const overlaps = (a, b) =>
      a && b && a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
    const problems = [];
    if (overlaps(boxes.line, boxes.face)) problems.push('covers her face');
    if (overlaps(boxes.line, boxes.bubble)) problems.push('covers the bubble');
    if (boxes.strip && (boxes.strip.left < 0 || boxes.strip.right > boxes.view.width))
      problems.push('leaves the column');
    const side =
      boxes.strip && boxes.face ? (boxes.strip.top >= boxes.face.bottom ? 'under' : 'above') : '-';
    await page.screenshot({
      path: join(tmpdir(), `buddy-lyrics-${name}.png`),
      omitBackground: true,
    });
    console.log(
      `${name.padEnd(10)} ${side.padEnd(6)} opacity ${boxes.stripOpacity} ${problems.join(', ') || 'ok'}  "${boxes.text.slice(0, 40)}"`,
    );
    return problems.length === 0;
  } finally {
    await app.close();
    rmSync(profile, { recursive: true, force: true });
  }
}

async function lyricsCases() {
  const mock = createMock();
  await new Promise((resolve) => mock.listen(0, '127.0.0.1', resolve));
  const url = `http://127.0.0.1:${mock.address().port}`;
  // Where the screen is, from a first look.
  const probe = await electron.launch({
    args: ['.', '--mute-audio'],
    cwd: join(__dirname, '..'),
    env: {
      ...process.env,
      BUDDY_USER_DATA: mkdtempSync(join(tmpdir(), 'buddy-profile-')),
      OPENJARVIS_URL: url,
    },
  });
  const area = await probe.evaluate(({ screen }) => screen.getPrimaryDisplay().workArea);
  await probe.close();
  const mid = { x: Math.round(area.x + area.width / 2), y: Math.round(area.y + area.height * 0.6) };
  const say = (text) => async (page) => {
    await page.fill('.input-panel textarea', text);
    await page.press('.input-panel textarea', 'Enter');
    await page.waitForSelector('.bubble.show', { timeout: 30_000 });
    await page.mouse.move(1, 1);
    await page.locator('.input-panel textarea').blur();
  };
  const cases = [
    ['usual', { position: mid }],
    ['long', { position: mid, song: { lines: [{ startMs: 0, endMs: 600000, text: LONG_LINE }] } }],
    ['corner', {}],
    ['top', { position: { x: mid.x, y: area.y + 180 } }],
    [
      'left-edge',
      {
        position: { x: area.x + 40, y: mid.y },
        song: { lines: [{ startMs: 0, endMs: 600000, text: LONG_LINE }] },
      },
    ],
    ['box', { position: mid, act: (page) => page.hover('.sprite-row') }],
    ['bubble', { act: say('weather') }],
    [
      'cjk-dark',
      {
        position: mid,
        theme: 'dark',
        song: {
          lang: 'ja',
          lines: [{ startMs: 0, endMs: 600000, text: '夜に駆ける 沈むように溶けてゆくように' }],
        },
      },
    ],
  ];
  let ok = true;
  try {
    for (const [name, opts] of cases) ok = (await lyricsCase(url, name, opts)) && ok;
  } finally {
    mock.close();
  }
  if (!ok) process.exit(1);
}

async function main() {
  if (process.argv[2] === '--lyrics') return lyricsCases();
  const messages = process.argv.slice(2);
  let mock = null;
  let url = process.env.OPENJARVIS_URL;
  if (!url) {
    mock = createMock();
    await new Promise((resolve) => mock.listen(0, '127.0.0.1', resolve));
    url = `http://127.0.0.1:${mock.address().port}`;
  }
  const profile = mkdtempSync(join(tmpdir(), 'buddy-profile-'));
  const app = await electron.launch({
    args: ['.', '--mute-audio'],
    cwd: join(__dirname, '..'),
    env: { ...process.env, OPENJARVIS_URL: url, BUDDY_USER_DATA: profile },
  });
  try {
    const page = await app.firstWindow();
    await page.waitForSelector('.sprite');
    await page.waitForTimeout(600);
    const shot = (name) =>
      page.screenshot({ path: join(tmpdir(), `buddy-${name}.png`), omitBackground: true });

    await shot('idle');
    await page.hover('.sprite-row');
    await page.waitForTimeout(300);
    await shot('hover');

    for (const [i, text] of messages.entries()) {
      await page.fill('.input-panel textarea', text);
      await page.press('.input-panel textarea', 'Enter');
      await page.waitForSelector('.bubble.show', { timeout: 120_000 });
      // The box stays editable while she works; data-busy says when the reply is in.
      await page.waitForFunction(
        () => document.querySelector('.input-panel')?.getAttribute('data-busy') === 'false',
      );
      await page.waitForTimeout(400);
      const reply = await page.textContent('.bubble-text');
      console.log(`> ${text}\n< ${reply}`);
      await page.hover('.sprite-row');
      await shot(`reply-${i + 1}`);
      if (i === 0 && process.env.BUDDY_SHOT) {
        copyFileSync(join(tmpdir(), 'buddy-reply-1.png'), process.env.BUDDY_SHOT);
      }
    }

    const settings = await openSettings(app, page);
    await settings.waitForTimeout(800);
    await settings.screenshot({
      path: join(tmpdir(), 'buddy-settings.png'),
      omitBackground: true,
    });
  } finally {
    await app.close();
    mock?.close();
    rmSync(profile, { recursive: true, force: true });
  }
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});

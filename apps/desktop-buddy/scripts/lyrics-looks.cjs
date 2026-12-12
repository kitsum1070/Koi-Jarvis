/**
 * Drives the built app through every lyrics design and checks what a user would
 * see and do: where the lyrics land, that they keep clear of her face, that the
 * see-through spot opens under the pointer, that the song's picture opens its
 * card, that its links go to the music service, that clicks pass through the
 * lyrics but not the picture, and the preview.
 *
 *   node scripts/lyrics-looks.cjs [case-name ...]
 *
 * Talks to scripts/mock-jarvis.cjs with sound muted and a throwaway profile.
 * Saves each window as %TEMP%\lyrics-look-<case>-<her|screen>[-card|-peek].png
 * with the windows' places in lyrics-look-<case>.json, for a look on a wallpaper.
 */
const { _electron: electron } = require('playwright');
const { mkdtempSync, rmSync, writeFileSync } = require('node:fs');
const { join } = require('node:path');
const { tmpdir } = require('node:os');
const { createMock } = require('./mock-jarvis.cjs');

const SONG = [
  'Streetlights hum a song we used to know',
  'Paper lanterns drifting on the bay',
  'Every window glowing soft and slow',
  'Stay until the morning turns to grey',
  'Hold the moment',
  'Lanterns rising, one more for the sky, and one more after that for the road home',
  'Quiet now',
  'Sing it once again',
].map((text, i) => ({ startMs: 1000 + i * 3500, endMs: 4400 + i * 3500, text }));

const CHINESE = [
  '天空好想下雨 我好想住你隔壁',
  '傻站在你家樓下 抬起頭 數烏雲',
  '如果場景裡出現一架鋼琴',
  '我會唱歌給你聽',
].map((text, i) => ({ startMs: 1000 + i * 4000, endMs: 4800 + i * 4000, text }));

const MID = { positionMs: 8200 };
const BREAK = {
  lines: [
    { startMs: 1000, endMs: 4000, text: 'Before the break' },
    { startMs: 16000, endMs: 19000, text: 'After the break' },
  ],
  positionMs: 7000,
};

/** Short and long lines in turn, so the background changes size every two seconds. */
const SHORT_LONG = {
  lines: Array.from({ length: 30 }, (_, i) => ({
    startMs: 1000 + i * 2000,
    endMs: 2900 + i * 2000,
    text: i % 2 ? 'Lanterns rising over the quiet bay tonight' : 'Hold on',
  })),
  positionMs: 1500,
};

/** [name, lyricsLook, song patch, extra checks]. */
const CASES = [
  ['island-top', {}, MID],
  [
    'island-right-light',
    { islandPlace: 'top-right', theme: 'light', backdrop: 'translucent' },
    MID,
  ],
  ['island-clock-glass', { islandPlace: 'clock', theme: 'glass' }, MID],
  ['island-her-candy', { islandPlace: 'her', theme: 'candy' }, MID],
  ['island-break', {}, BREAK],
  ['island-no-lyrics', {}, { lyricsStatus: 'none' }],
  ['captions-bottom-bare', { design: 'captions', backdrop: 'none' }, MID],
  [
    'captions-top-smooth',
    {
      design: 'captions',
      captionsPlace: 'top',
      fill: 'smooth',
      highlight: 'pink',
      lines: { captions: 1 },
    },
    MID,
  ],
  [
    'captions-intro',
    { design: 'captions' },
    {
      lines: [
        { startMs: 9000, endMs: 12000, text: 'First line after the intro' },
        { startMs: 12000, endMs: 15000, text: 'Second line' },
      ],
      positionMs: 0,
    },
  ],
  ['stack-3', { design: 'stack' }, MID],
  ['stack-5-pixel', { design: 'stack', theme: 'pixel', lines: { stack: 5 } }, MID],
  [
    'stack-chinese',
    { design: 'stack', theme: 'light' },
    { lines: CHINESE, lang: 'zh-Hant', positionMs: 6000 },
  ],
  ['bubble-light', { design: 'bubble', theme: 'light' }, MID],
  ['bubble-dots', { design: 'bubble', breaks: 'dots' }, BREAK],
  [
    'columns-custom',
    { design: 'columns', backdrop: 'custom', background: 30, text: 80 },
    { lines: CHINESE, lang: 'zh-Hant', positionMs: 6000 },
  ],
  ['columns-english', { design: 'columns' }, MID],
  [
    'columns-english-5-big',
    { design: 'columns', lines: { columns: 5 }, size: 140, theme: 'pixel' },
    { positionMs: 19000 },
  ],
  ['columns-english-no-lyrics', { design: 'columns' }, { lyricsStatus: 'none' }],
  ['island-no-cover', { card: { cover: false } }, MID],
  [
    'captions-no-cover',
    { design: 'captions', backdrop: 'none', title: false, card: { cover: false } },
    MID,
  ],
  ['bubble-no-cover', { design: 'bubble', title: false, card: { cover: false } }, MID],
  ['stack-no-cover', { design: 'stack', title: false, card: { cover: false } }, MID],
  [
    'columns-no-cover',
    { design: 'columns', card: { cover: false } },
    { lines: CHINESE, lang: 'zh-Hant', positionMs: 6000 },
  ],
  ['island-no-lyrics-no-cover', { card: { cover: false } }, { lyricsStatus: 'none' }],
  ['island-big-gold', { size: 160, highlight: 'gold' }, MID],
  ['island-still-pointer', {}, SHORT_LONG, { still: true }],
  ['bubble-still-pointer', { design: 'bubble' }, SHORT_LONG, { still: true }],
];

const box = (r) => r && { left: r.x, top: r.y, right: r.x + r.width, bottom: r.y + r.height };
const overlaps = (a, b) =>
  a && b && a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;

async function waitFor(fn, what, ms = 8000) {
  for (let i = 0; i < ms / 100; i++) {
    const v = await fn();
    if (v) return v;
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error(`Timed out waiting for ${what}.`);
}

async function runCase(url, area, [name, look, song, extra = {}]) {
  const profile = mkdtempSync(join(tmpdir(), 'buddy-profile-'));
  const position = {
    x: Math.round(area.x + area.width * 0.35),
    y: Math.round(area.y + area.height * 0.7),
  };
  writeFileSync(
    join(profile, 'settings.json'),
    JSON.stringify({
      settingsVersion: 3,
      position,
      theme: 'light',
      jarvisUrl: url,
      lyricsLook: look,
    }),
  );
  await fetch(`${url}/mock/lyrics`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({
      lines: SONG,
      lang: 'en',
      status: 'playing',
      lyricsStatus: 'synced',
      positionMs: 0,
      ...song,
    }),
  });
  const app = await electron.launch({
    args: ['.', '--mute-audio'],
    cwd: join(__dirname, '..'),
    env: { ...process.env, OPENJARVIS_URL: url, BUDDY_USER_DATA: profile },
  });
  const problems = [];
  const notes = [];
  let reported = false;
  const finish = () => {
    if (!reported)
      console.log(
        `${name.padEnd(22)} ${problems.length ? 'FAIL ' + problems.join('; ') : 'ok'}\n    ${notes.join(' | ')}`,
      );
    reported = true;
    return problems.length === 0;
  };
  try {
    // Links and pass-through as the app asks for them, without opening a browser.
    await app.evaluate(({ shell, BrowserWindow, Menu }) => {
      // Her right-click menu is caught instead of opened on screen.
      globalThis.menus = [];
      Menu.prototype.popup = function () {
        globalThis.menus.push(this);
      };
      globalThis.opened = [];
      shell.openExternal = async (u) => {
        globalThis.opened.push(u);
      };
      globalThis.ignoring = {};
      const set = BrowserWindow.prototype.setIgnoreMouseEvents;
      BrowserWindow.prototype.setIgnoreMouseEvents = function (ignore, opts) {
        globalThis.ignoring[this.webContents.getURL().endsWith('#lyrics') ? 'screen' : 'her'] =
          ignore;
        return set.call(this, ignore, opts);
      };
    });
    const her = await app.firstWindow();
    await her.waitForSelector('.sprite');
    const design = look.design ?? 'island';
    const onScreen = design === 'captions' || (design === 'island' && look.islandPlace !== 'her');
    const page = onScreen
      ? await waitFor(
          () => app.windows().find((w) => w.url().endsWith('#lyrics')),
          'the lyrics window',
        )
      : her;
    if (!onScreen && app.windows().some((w) => w.url().endsWith('#lyrics')))
      problems.push('a lyrics window opened for lyrics beside her');
    await page.waitForSelector('.ly-surface', { timeout: 10_000 });
    await page.waitForTimeout(900);

    const places = await app.evaluate(({ BrowserWindow }) =>
      BrowserWindow.getAllWindows()
        .filter((w) => w.isVisible())
        .map((w) => ({ url: w.webContents.getURL(), bounds: w.getBounds() })),
    );
    const herPlace = places.find((p) => !p.url.includes('#'))?.bounds;
    const screenPlace = places.find((p) => p.url.endsWith('#lyrics'))?.bounds;
    writeFileSync(
      join(tmpdir(), `lyrics-look-${name}.json`),
      JSON.stringify({ her: herPlace, screen: screenPlace }),
    );

    const state = () =>
      page.evaluate(() => {
        const r = (sel) => {
          const el = document.querySelector(sel);
          if (!el) return null;
          const b = el.getBoundingClientRect();
          return { x: b.x, y: b.y, width: b.width, height: b.height };
        };
        const txt = document.querySelector('.ly-txt');
        return {
          view: { width: innerWidth, height: innerHeight },
          surface: r('.ly-surface'),
          handle: r('.ly-handle'),
          card: r('.ly-card'),
          text: document.querySelector('.ly-surface')?.textContent ?? '',
          textOpacity: txt ? Number(getComputedStyle(txt).opacity) : 0,
          peeking: document.querySelector('.ly-surface')?.classList.contains('peeking') ?? false,
          peekR: document.querySelector('.ly-surface')
            ? getComputedStyle(document.querySelector('.ly-surface')).getPropertyValue('--peek-r')
            : '',
          peekAt: (() => {
            const el = document.querySelector('.ly-surface');
            if (!el) return null;
            const b = el.getBoundingClientRect();
            return {
              x: b.x + parseFloat(el.style.getPropertyValue('--peek-x')),
              y: b.y + parseFloat(el.style.getPropertyValue('--peek-y')),
            };
          })(),
          overflowing: [...document.querySelectorAll('.ly-surface, .ly-card')].some((el) => {
            const b = el.getBoundingClientRect();
            return (
              b.left < -1 || b.top < -1 || b.right > innerWidth + 1 || b.bottom > innerHeight + 1
            );
          }),
        };
      });
    const s = await state();
    notes.push(
      `"${s.text.slice(0, 44)}"`,
      `${Math.round(s.surface.width)}x${Math.round(s.surface.height)}`,
    );
    if (s.overflowing) problems.push('lyrics leave their window');
    if (s.textOpacity <= 0.05) problems.push('text is invisible');
    if (!onScreen) {
      const face = box(await her.locator('.sprite-row').boundingBox());
      if (overlaps(box(s.surface), face)) problems.push('covers her face');
    }
    await page.screenshot({
      path: join(tmpdir(), `lyrics-look-${name}-${onScreen ? 'screen' : 'her'}.png`),
      omitBackground: true,
    });

    // The see-through spot follows the pointer over the lyrics' text.
    const sx = s.surface.x + s.surface.width * 0.62;
    const sy = s.surface.y + s.surface.height / 2;
    await page.mouse.move(sx - 30, sy);
    await page.mouse.move(sx, sy, { steps: 3 });
    await page.waitForTimeout(300);
    const p = await state();
    const peekOn = look.peek !== false;
    if (peekOn && (!p.peeking || !(parseFloat(p.peekR) > 10)))
      problems.push(`no see-through spot (${p.peekR})`);
    // With the pointer kept still, the spot stays under it while the background changes size
    // round it, and goes once the background no longer reaches the pointer.
    if (peekOn && extra.still) {
      const widths = new Set([Math.round(p.surface.width)]);
      for (let i = 0; i < 4; i++) {
        await page.waitForTimeout(1100);
        const l = await state();
        widths.add(Math.round(l.surface.width));
        const b = box(l.surface);
        const inside = sx >= b.left && sx <= b.right && sy >= b.top && sy <= b.bottom;
        const off = l.peekAt ? Math.hypot(l.peekAt.x - sx, l.peekAt.y - sy) : Infinity;
        if (inside && (!l.peeking || off > 2))
          problems.push(`spot left a still pointer (${Math.round(off)} px off)`);
        if (!inside && l.peeking) problems.push('spot stays after the background moved away');
      }
      if (widths.size < 2) problems.push('background never changed size');
      notes.push(`widths ${[...widths].join(', ')}`);
    }
    const ignoringText = await app.evaluate(() => globalThis.ignoring);
    if (ignoringText[onScreen ? 'screen' : 'her'] !== true) problems.push('the lyrics take clicks');
    await page.screenshot({
      path: join(tmpdir(), `lyrics-look-${name}-peek.png`),
      omitBackground: true,
    });

    // With cover art off no picture shows; her menu's Song details opens the card.
    if (look.card?.cover === false) {
      if (s.handle) problems.push('a picture shows with cover art off');
      await her.click('.sprite-row', { button: 'right' });
      await her.waitForTimeout(200);
      const enabled = await app.evaluate(() => {
        const lyrics = globalThis.menus.at(-1).items.find((i) => i.label === 'Lyrics');
        const item = lyrics.submenu.items.find((i) => i.label === 'Song details');
        if (item.enabled) item.click();
        return item.enabled;
      });
      if (!enabled) problems.push('Song details is greyed out');
      else {
        await page.waitForSelector('.ly-card', { timeout: 3000 });
        await page.waitForTimeout(700);
        const c = await state();
        if (c.overflowing) problems.push('card leaves the window');
        notes.push(
          `card: ${(await page.locator('.ly-card').innerText()).replace(/\s+/g, ' ').slice(0, 50)}`,
        );
        await page.screenshot({
          path: join(tmpdir(), `lyrics-look-${name}-card.png`),
          omitBackground: true,
        });
      }
      return finish();
    }

    // The picture takes the mouse and opens the card.
    await page.mouse.move(s.handle.x + s.handle.width / 2, s.handle.y + s.handle.height / 2, {
      steps: 2,
    });
    await page.waitForTimeout(150);
    const ignoringHandle = await app.evaluate(() => globalThis.ignoring);
    if (ignoringHandle[onScreen ? 'screen' : 'her'] !== false)
      problems.push('the picture lets clicks through');
    const q = await state();
    if (q.peeking) problems.push('see-through spot over the picture');
    await page.click('.ly-handle', { force: true });
    await page.waitForSelector('.ly-card', { timeout: 3000 });
    await page.waitForTimeout(700);
    const c = await state();
    if (c.overflowing) problems.push('card leaves the window');
    if (!onScreen) {
      const face = box(await her.locator('.sprite-row').boundingBox());
      if (overlaps(box(c.card), face)) notes.push('card over her face');
    }
    const cardText = await page.locator('.ly-card').innerText();
    notes.push(`card: ${cardText.replace(/\s+/g, ' ').slice(0, 70)}`);
    await page.screenshot({
      path: join(tmpdir(), `lyrics-look-${name}-card.png`),
      omitBackground: true,
    });
    const title = page.locator('.ly-card-title');
    if ((await title.evaluate((el) => el.tagName)) === 'A') {
      await title.click();
      const opened = await app.evaluate(() => globalThis.opened);
      if (!opened.length) problems.push('song link opened nothing');
      else notes.push(`opens ${opened.at(-1)}`);
    } else if (song.lyricsStatus !== 'none') {
      notes.push('title is not a link');
    }
    // The card closes when the picture is clicked again.
    await page.click('.ly-handle', { force: true });
    await page.waitForTimeout(300);
    if (await page.locator('.ly-card').count())
      problems.push('card stays open after a second click');
  } catch (e) {
    problems.push(String(e.message ?? e).split('\n')[0]);
  } finally {
    await app.close();
    rmSync(profile, { recursive: true, force: true });
  }
  return finish();
}

async function preview(url) {
  const profile = mkdtempSync(join(tmpdir(), 'buddy-profile-'));
  writeFileSync(
    join(profile, 'settings.json'),
    JSON.stringify({ settingsVersion: 3, jarvisUrl: url }),
  );
  await fetch(`${url}/mock/lyrics`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ status: 'paused', lyricsStatus: 'synced', lines: SONG, positionMs: 0 }),
  });
  const app = await electron.launch({
    args: ['.', '--mute-audio'],
    cwd: join(__dirname, '..'),
    env: { ...process.env, OPENJARVIS_URL: url, BUDDY_USER_DATA: profile },
  });
  const problems = [];
  try {
    const her = await app.firstWindow();
    await her.waitForSelector('.sprite');
    await her.evaluate(() => window.buddy.lyrics.preview());
    const page = await waitFor(
      () => app.windows().find((w) => w.url().endsWith('#lyrics')),
      'the lyrics window',
    );
    await page.waitForSelector('.ly-surface', { timeout: 5000 });
    await page.waitForTimeout(2500);
    const text = await page.locator('.ly-surface').innerText();
    if (!text.includes('Streetlights')) problems.push(`preview shows "${text}"`);
  } catch (e) {
    problems.push(String(e.message ?? e).split('\n')[0]);
  } finally {
    await app.close();
    rmSync(profile, { recursive: true, force: true });
  }
  console.log(`${'preview'.padEnd(22)} ${problems.length ? 'FAIL ' + problems.join('; ') : 'ok'}`);
  return problems.length === 0;
}

async function main() {
  const only = process.argv.slice(2);
  const mock = createMock();
  await new Promise((resolve) => mock.listen(0, '127.0.0.1', resolve));
  const url = `http://127.0.0.1:${mock.address().port}`;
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
  let ok = true;
  try {
    for (const c of CASES)
      if (!only.length || only.includes(c[0])) ok = (await runCase(url, area, c)) && ok;
    if (!only.length || only.includes('preview')) ok = (await preview(url)) && ok;
  } finally {
    mock.close();
  }
  if (!ok) process.exit(1);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});

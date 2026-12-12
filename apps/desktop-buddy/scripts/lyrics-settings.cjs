/**
 * Drives the lyrics part of settings in the built app: every design and place
 * reaches the desktop at once (a lyrics window for the screen, the slot beside
 * her otherwise), the custom background shows its sliders, the preview plays and can be stopped from settings, her menu and its card,
 * the keyboard reaches every choice, and axe finds nothing in the panel or the
 * lyrics window. Screenshots go to %TEMP%\lyrics-settings-*.png.
 *
 *   node scripts/lyrics-settings.cjs
 *
 * Uses scripts/mock-jarvis.cjs, a throwaway profile and muted sound. Set AXE to
 * the path of axe.min.js (axe-core) to run the accessibility check.
 */
const { _electron: electron } = require('playwright');
const { mkdtempSync, rmSync, writeFileSync, readFileSync, existsSync } = require('node:fs');
const { join } = require('node:path');
const { tmpdir } = require('node:os');
const { createMock } = require('./mock-jarvis.cjs');

const AXE = process.env.AXE ?? '';

async function axe(page, label) {
  if (!AXE || !existsSync(AXE)) return [];
  // Evaluated through the debugger, which the page's content security policy does not cover.
  await page.evaluate(readFileSync(AXE, 'utf8'));
  const result = await page.evaluate(async () => {
    // eslint-disable-next-line no-undef
    const r = await axe.run(document, { resultTypes: ['violations'] });
    return r.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`);
  });
  return result.map((v) => `${label} ${v}`);
}

async function main() {
  const mock = createMock();
  await new Promise((resolve) => mock.listen(0, '127.0.0.1', resolve));
  const url = `http://127.0.0.1:${mock.address().port}`;
  const profile = mkdtempSync(join(tmpdir(), 'buddy-profile-'));
  writeFileSync(
    join(profile, 'settings.json'),
    JSON.stringify({ settingsVersion: 3, jarvisUrl: url }),
  );
  await fetch(`${url}/mock/lyrics`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ status: 'playing', lyricsStatus: 'synced', positionMs: 4000 }),
  });
  const app = await electron.launch({
    args: ['.', '--mute-audio'],
    cwd: join(__dirname, '..'),
    env: { ...process.env, OPENJARVIS_URL: url, BUDDY_USER_DATA: profile },
  });
  const problems = [];
  const check = (ok, what) => {
    if (!ok) problems.push(what);
  };
  const lyricsWindow = () => app.windows().find((w) => w.url().endsWith('#lyrics'));
  // Script errors in any window are failures too.
  const watch = (w) =>
    w.on('pageerror', (e) => problems.push(`${w.url().split('#')[1] ?? 'her'}: ${e.message}`));
  app.windows().forEach(watch);
  app.on('window', watch);
  try {
    // Her right-click menu is caught instead of opened on screen.
    await app.evaluate(({ Menu }) => {
      globalThis.__menus = [];
      Menu.prototype.popup = function () {
        globalThis.__menus.push(this);
      };
    });
    const her = await app.firstWindow();
    await her.waitForSelector('.sprite');
    await her.click('.gear', { force: true });
    let settings;
    for (let i = 0; i < 100 && !settings; i++) {
      settings = app.windows().find((w) => w.url().endsWith('#settings'));
      if (!settings) await her.waitForTimeout(100);
    }
    await settings.waitForSelector('.ls');
    await settings.waitForTimeout(500);
    const section = settings.locator('.ls');
    await section.scrollIntoViewIfNeeded();
    await settings.screenshot({ path: join(tmpdir(), 'lyrics-settings-top.png') });

    // The default: the island at the top of the screen.
    check(!!lyricsWindow(), 'no lyrics window for the island at the top');
    const tile = (name) => settings.locator('.ls-tile', { hasText: name });

    // Designs beside her close the lyrics window and use her slot.
    for (const name of ['Stack', 'Bubble', 'Vertical']) {
      await tile(name).click();
      await settings.waitForTimeout(700);
      check(!lyricsWindow(), `${name}: lyrics window stayed open`);
      check(
        (await her.locator('.ly-her .ly-surface').count()) === 1,
        `${name}: nothing beside her`,
      );
      const lines = settings.locator('fieldset', { hasText: 'Lines' });
      check((await lines.count()) === 1, `${name}: no lines choice`);
    }
    await tile('Captions').click();
    await settings.waitForTimeout(900);
    check(!!lyricsWindow(), 'captions: no lyrics window');
    check(
      await settings.locator('legend', { hasText: 'Sung words fill' }).isVisible(),
      'captions: no fill choice',
    );
    await tile('Island').click();
    await settings.waitForTimeout(500);
    await settings.locator('.ls-seg label', { hasText: 'Beside her' }).click();
    await settings.waitForTimeout(700);
    check(!lyricsWindow(), 'island beside her: lyrics window stayed open');
    check(
      (await her.locator('.ly-her .ly-island').count()) === 1,
      'island beside her: not beside her',
    );
    await settings.locator('.ls-seg label', { hasText: 'By the clock' }).click();
    await settings.waitForTimeout(900);
    const screenWin = lyricsWindow();
    check(!!screenWin, 'island by the clock: no lyrics window');
    if (screenWin) {
      const bounds = await app.evaluate(({ BrowserWindow, screen }) => {
        const w = BrowserWindow.getAllWindows().find((x) =>
          x.webContents.getURL().endsWith('#lyrics'),
        );
        return { win: w.getBounds(), area: screen.getPrimaryDisplay().workArea };
      });
      const { win, area } = bounds;
      check(
        win.x + win.width === area.x + area.width && win.y + win.height === area.y + area.height,
        `island by the clock: window at ${JSON.stringify(win)} in ${JSON.stringify(area)}`,
      );
    }

    // Custom background shows its sliders, and they reach the lyrics.
    await settings.locator('.ls-seg label', { hasText: 'Custom' }).click();
    await settings.waitForTimeout(300);
    const sliders = settings.locator('.ls-sliders input[type=range]');
    check((await sliders.count()) === 2, 'custom background: no sliders');
    await sliders.nth(0).fill('20');
    await settings.waitForTimeout(600);
    const page = lyricsWindow();
    if (page) {
      await page.waitForSelector('.ly', { timeout: 5000 }).catch(() => {});
      const bgA = await page.evaluate(() =>
        getComputedStyle(document.querySelector('.ly')).getPropertyValue('--ly-bg-a').trim(),
      );
      check(bgA === '0.2', `custom background reached the lyrics as ${bgA}`);
      const bare = await page.evaluate(() =>
        document.querySelector('.ly').classList.contains('bare'),
      );
      check(bare, 'a faint background did not switch to outlined text');
    }
    await settings.screenshot({
      path: join(tmpdir(), 'lyrics-settings-custom.png'),
      fullPage: true,
    });

    // Keyboard: arrows move within a choice.
    await settings.locator('.ls-tile input').first().focus();
    await settings.keyboard.press('ArrowRight');
    await settings.waitForTimeout(300);
    const design = await settings.evaluate(() => {
      const checked = document.querySelector('.ls-tile input:checked');
      return checked?.closest('.ls-tile')?.textContent ?? '';
    });
    check(design === 'Captions', `arrow key picked "${design}"`);

    // More options open, and the whole section scrolls into view for a full screenshot.
    await settings.locator('.ls-more > summary').click();
    await settings.waitForTimeout(200);
    await settings.evaluate(() => document.querySelector('.settings').scrollTo(0, 0));
    const shots = await settings.evaluate(() => {
      const panel = document.querySelector('.settings');
      const ls = document.querySelector('.ls').closest('section');
      return { top: ls.offsetTop, height: ls.offsetHeight, view: panel.clientHeight };
    });
    for (let y = shots.top, i = 0; y < shots.top + shots.height; y += shots.view - 40, i++) {
      await settings.evaluate((top) => document.querySelector('.settings').scrollTo(0, top), y);
      await settings.waitForTimeout(150);
      await settings.screenshot({ path: join(tmpdir(), `lyrics-settings-part${i}.png`) });
    }

    // The preview shows in place of a playing song, and the user picks which one stays.
    const song = (patch) =>
      fetch(`${url}/mock/lyrics`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(patch),
      });
    const previewButton = settings.locator('.ls-preview button');
    const hint = () => settings.locator('.ls-preview [role=status]').textContent();
    const shown = () =>
      (lyricsWindow() ?? her).evaluate(
        () => document.querySelector('.ly-surface')?.textContent ?? '',
      );
    const sample = (text) => text.includes('Paper Lanterns') || text.includes('Streetlights');
    await song({ status: 'playing', title: 'Quiet Lantern' });
    await settings.waitForTimeout(800);
    check((await hint()).includes('in place of Quiet Lantern'), `hint before: "${await hint()}"`);

    // Stopped from the settings button.
    await previewButton.click();
    await settings.waitForTimeout(1500);
    check(sample(await shown()), `preview shows "${await shown()}"`);
    check((await previewButton.textContent()) === 'Stop preview', 'button did not turn to Stop');
    check((await hint()).includes('showing in place of Quiet Lantern'), `hint: "${await hint()}"`);
    await previewButton.click();
    await settings.waitForTimeout(800);
    check(!sample(await shown()), `Stop preview left "${await shown()}"`);
    check((await previewButton.textContent()) === 'Preview', 'button stayed on Stop');

    // Stopped from her right-click menu.
    await previewButton.click();
    await settings.waitForTimeout(800);
    await her.click('.sprite-row', { button: 'right' });
    await her.waitForTimeout(200);
    const first = await app.evaluate(() => {
      const menu = globalThis.__menus.at(-1);
      const item = menu.items.find((i) => i.label === 'Lyrics').submenu.items[0];
      const label = item.label;
      if (label === 'Stop preview') item.click();
      return label;
    });
    check(first === 'Stop preview', `her Lyrics menu starts with "${first}"`);
    await settings.waitForTimeout(800);
    check(!sample(await shown()), `menu Stop preview left "${await shown()}"`);

    // A song starting during the preview takes over.
    await previewButton.click();
    await settings.waitForTimeout(800);
    await song({ title: 'Another Lantern', positionMs: 4000 });
    await settings.waitForTimeout(1200);
    check(!sample(await shown()), `a new song left the preview: "${await shown()}"`);
    check(
      (await previewButton.textContent()) === 'Preview',
      'button stayed on Stop after a new song',
    );

    // The preview plays even with the music paused, and its card can stop it.
    await song({ status: 'paused' });
    await settings.waitForTimeout(500);
    await previewButton.click();
    await settings.waitForTimeout(2600);
    check(sample(await shown()), `paused preview shows "${await shown()}"`);
    check((await hint()).includes('showing on your desktop'), `paused hint: "${await hint()}"`);
    const lyricsPage = lyricsWindow() ?? her;
    await lyricsPage.click('.ly-handle', { force: true });
    await lyricsPage.waitForSelector('.ly-card', { timeout: 3000 });
    await lyricsPage.locator('.ly-card button', { hasText: 'Stop preview' }).click();
    await settings.waitForTimeout(800);
    check(!sample(await shown()), `card Stop preview left "${await shown()}"`);
    check(
      (await previewButton.textContent()) === 'Preview',
      'button stayed on Stop after the card',
    );
    // Back to a preview for the accessibility check of the card below.
    await previewButton.click();
    await settings.waitForTimeout(1200);

    problems.push(...(await axe(settings, 'settings')));
    const lw = lyricsWindow();
    if (lw) {
      await lw.click('.ly-handle', { force: true }).catch(() => {});
      await lw.waitForTimeout(400);
      problems.push(...(await axe(lw, 'lyrics window')));
    }
  } catch (e) {
    problems.push(String(e.message ?? e).split('\n')[0]);
  } finally {
    await app.close();
    mock.close();
    rmSync(profile, { recursive: true, force: true });
  }
  console.log(problems.length ? `FAIL\n  ${problems.join('\n  ')}` : 'ok');
  if (problems.length) process.exit(1);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});

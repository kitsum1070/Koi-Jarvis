/**
 * Drives every lyrics control end to end on the real desktop.
 *
 *   node scripts/lyrics-controls.cjs
 *
 * Runs the repo's silent fixture player (pinned, muted, local lyrics only) and
 * the built buddy (muted, throwaway profile) against the running Jarvis
 * server. Her right-click menu and the tray menu are the real native menus:
 * their items are read and clicked from the main process, so no keys or
 * clicks reach the rest of the desktop. Settings are put back afterwards.
 */
const { _electron: electron } = require('playwright');
const { spawn } = require('node:child_process');
const { mkdtempSync, rmSync, writeFileSync } = require('node:fs');
const { join } = require('node:path');
const { homedir, tmpdir } = require('node:os');

const REPO = join(__dirname, '..', '..', '..');
const URL = process.env.OPENJARVIS_URL || 'http://127.0.0.1:8000';
const PYTHON = process.env.JARVIS_PYTHON || join(REPO, '.venv', 'Scripts', 'python.exe');

const api = async (path, init = {}) => {
  const res = await fetch(`${URL}${path}`, {
    ...init,
    headers: init.body ? { 'content-type': 'application/json' } : {},
  });
  return res.json();
};

let failures = 0;
function check(what, ok, detail = '') {
  if (!ok) failures += 1;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${what}${detail ? `  (${detail})` : ''}`);
}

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

async function main() {
  const before = await api('/v1/lyrics/settings');
  const fixture = spawn(PYTHON, ['scripts/lyrics_fixture.py', '--url', URL, '--hold', '150'], {
    cwd: REPO,
    stdio: 'ignore',
  });
  const profile = mkdtempSync(join(tmpdir(), 'buddy-profile-'));
  writeFileSync(
    join(profile, 'settings.json'),
    JSON.stringify({
      settingsVersion: 3,
      jarvisUrl: URL,
      lyricsLook: { design: 'island', islandPlace: 'her' },
    }),
  );
  const app = await electron.launch({
    args: ['.', '--mute-audio'],
    cwd: join(__dirname, '..'),
    env: { ...process.env, OPENJARVIS_URL: URL, BUDDY_USER_DATA: profile },
  });
  try {
    // Catch the native menus as they are shown or set, instead of opening them on screen.
    await app.evaluate(({ Menu, Tray }) => {
      globalThis.__menus = [];
      globalThis.__trays = [];
      Menu.prototype.popup = function () {
        globalThis.__menus.push(this);
      };
      const set = Tray.prototype.setContextMenu;
      Tray.prototype.setContextMenu = function (menu) {
        globalThis.__trays.push(menu);
        return set.call(this, menu);
      };
    });
    const page = await app.firstWindow();
    await page.waitForSelector('.sprite');
    // Music the user is playing may show first; wait for the fixture's song.
    await page.waitForFunction(
      () => /quiet line/.test(document.querySelector('.ly-her .ly-main')?.textContent ?? ''),
      null,
      { timeout: 20_000 },
    );
    const lineText = () =>
      page
        .locator('.ly-her .ly-main')
        .first()
        .textContent({ timeout: 500 })
        .catch(() => '');
    // Lyrics that share her bubble's place step aside while the pointer is on her.
    const pointerAway = () => page.mouse.move(2, 2);

    const lyricsMenu = async () => {
      await page.click('.sprite-row', { button: 'right' });
      await page.waitForTimeout(150);
      await pointerAway();
      return app.evaluate(() => {
        const menu = globalThis.__menus[globalThis.__menus.length - 1];
        const lyrics = menu.items.find((i) => i.label === 'Lyrics');
        return lyrics.submenu.items.map((i) => ({
          label: i.label,
          enabled: i.enabled,
          checked: i.checked,
        }));
      });
    };
    const click = async (label) => {
      await page.click('.sprite-row', { button: 'right' });
      await page.waitForTimeout(150);
      await pointerAway();
      await app.evaluate((_e, wanted) => {
        const menu = globalThis.__menus[globalThis.__menus.length - 1];
        const lyrics = menu.items.find((i) => i.label === 'Lyrics');
        lyrics.submenu.items.find((i) => i.label === wanted).click();
      }, label);
    };
    const bubbleSays = async (text) => {
      try {
        await page.waitForFunction(
          (t) => document.querySelector('.bubble.show .bubble-text')?.textContent?.includes(t),
          text,
          { timeout: 5000 },
        );
        return true;
      } catch {
        return false;
      }
    };
    const item = (items, label) => items.find((i) => i.label === label) ?? {};

    let items = await lyricsMenu();
    check(
      'menu names the song',
      items[0].label === 'Quiet Lantern Fixture · The Test Fixtures',
      items[0].label,
    );
    check('status line is greyed out', items[0].enabled === false);
    check('Show lyrics is ticked', item(items, 'Show lyrics').checked === true);
    check('Reset timing waits for a change', item(items, 'Reset timing').enabled === false);

    await click('Earlier by 0.5 s');
    check('Earlier by 0.5 s', await bubbleSays('Lyrics 0.5 s earlier for this song.'));
    let now = await api('/v1/lyrics/now');
    check(
      'song offset stored',
      now.lyrics.songOffsetMs === 500,
      `songOffsetMs ${now.lyrics.songOffsetMs}`,
    );
    await click('Later by 0.5 s');
    await click('Later by 0.5 s');
    check('Later by 0.5 s twice', await bubbleSays('Lyrics 0.5 s later for this song.'));
    items = await lyricsMenu();
    check('Reset timing offered after a change', item(items, 'Reset timing').enabled === true);
    await click('Reset timing');
    check('Reset timing', await bubbleSays('Lyrics timing reset for this song.'));

    await click('Hide for this song');
    check('Hide for this song', await bubbleSays('Lyrics hidden for this song.'));
    await page.waitForTimeout(400);
    check('lyrics gone while hidden', (await page.locator('.ly-her .ly-surface').count()) === 0);
    items = await lyricsMenu();
    check('menu says hidden', items[0].label === 'Hidden for this song', items[0].label);
    await click('Show for this song');
    check('Show for this song', await bubbleSays('Lyrics back on for this song.'));
    await page.waitForSelector('.ly-her .ly-sung', { timeout: 5000 });
    check('lyrics back', /quiet line/.test(await lineText()));

    await click('Show full lyrics');
    check('Show full lyrics', await bubbleSays('quiet line 01'));
    check(
      'full lyrics name the song',
      await bubbleSays('Quiet Lantern Fixture · The Test Fixtures'),
    );

    await click('Show lyrics');
    await page.waitForTimeout(600);
    check('Show lyrics off hides them', (await page.locator('.ly-her .ly-surface').count()) === 0);
    check('Show lyrics off is stored in Jarvis', (await api('/v1/lyrics/settings')).show === false);
    const tray = await app.evaluate(() => {
      const menu = globalThis.__trays[globalThis.__trays.length - 1];
      return menu?.items.find((i) => i.label === 'Show lyrics')?.checked;
    });
    check('tray tick follows', tray === false);
    await app.evaluate(() => {
      const menu = globalThis.__trays[globalThis.__trays.length - 1];
      menu.items.find((i) => i.label === 'Show lyrics').click();
    });
    await page.waitForSelector('.ly-her .ly-sung', { timeout: 5000 });
    check('tray Show lyrics turns it back on', (await api('/v1/lyrics/settings')).show === true);

    // Settings panel: the controls write to Jarvis.
    let settings = await openSettings(app, page);
    await settings.locator('.settings-nav button', { hasText: 'Lyrics' }).click();
    const show = settings.getByLabel('Show lyrics', { exact: true });
    await show.waitFor();
    check('settings: show box ticked', await show.isChecked());
    await settings.locator('#ls-timing').fill('-300');
    await page.waitForTimeout(800);
    check('settings: timing slider', (await api('/v1/lyrics/settings')).global_offset_ms === 300);
    now = await api('/v1/lyrics/now');
    check(
      'global offset reaches the stream',
      now.lyrics.offsetMs === 300,
      `offsetMs ${now.lyrics.offsetMs}`,
    );
    await settings.locator('#ls-timing').fill('0');
    await settings.locator('.ls-more > summary').click();
    const full = settings.getByLabel('Hide when an app is full screen');
    await full.uncheck();
    await page.waitForTimeout(500);
    check(
      'settings: full screen box',
      (await api('/v1/lyrics/settings')).hide_fullscreen === false,
    );
    await full.check();
    await page.waitForTimeout(500);
    await settings.click('.settings .close');

    await click('Wrong lyrics');
    check(
      'Wrong lyrics with nothing else',
      await bubbleSays('No other lyrics found, so they are hidden for this song.'),
    );
    items = await lyricsMenu();
    check(
      'menu says none found',
      items[0].label === 'No lyrics found for this song',
      items[0].label,
    );

    settings = await openSettings(app, page);
    await settings.getByRole('button', { name: 'Clear saved lyrics' }).click();
    await settings.getByRole('button', { name: 'Clear', exact: true }).click();
    await settings.waitForSelector('.settings .note');
    check(
      'Clear saved lyrics',
      (await settings.textContent('.settings .note')) === 'Saved lyrics cleared.',
    );
    await settings.click('.settings .close');
    await page.waitForSelector('.ly-her .ly-sung', { timeout: 8000 }).catch(() => {});
    check('cleared choice: lyrics found again', /quiet line/.test(await lineText()));
  } finally {
    await app.close();
    rmSync(profile, { recursive: true, force: true });
    fixture.kill();
    // Stopped early, the fixture cannot remove its own lyrics files.
    rmSync(join(homedir(), '.openjarvis', 'lyrics', '_fixture'), { recursive: true, force: true });
    await api('/v1/lyrics/settings', {
      method: 'PUT',
      body: JSON.stringify({
        show: before.show,
        online: before.online,
        global_offset_ms: before.global_offset_ms,
        hide_fullscreen: before.hide_fullscreen,
        pin: before.pin,
      }),
    });
  }
  console.log(failures ? `${failures} failed` : 'All controls work.');
  process.exit(failures ? 1 : 0);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});

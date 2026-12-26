/**
 * The user's own YouTube playlists on the Music page, unseen: signing in, opening, moving,
 * removing and adding songs, searching in them, what YouTube refuses, and signing out.
 *
 *   node scripts/hidden.cjs scripts/music-youtube.cjs
 *
 * Set AXE to the path of axe.min.js (axe-core) to run the accessibility check.
 */
const { readFileSync } = require('node:fs');

const AXE = process.env.AXE ? readFileSync(process.env.AXE, 'utf8') : '';
const NOT_ENABLED = 'Switch on YouTube Data API v3 in your Google project, then try again.';

module.exports = async ({ openKoi, check, until }) => {
  const koi = await openKoi({ settings: { theme: process.env.THEME ?? 'dark' } });
  const account = { configured: true, signedIn: false, name: '', waiting: false, problem: '' };
  const say = (patch, gives = {}) =>
    koi.tell('/mock/music', { gives: { account: { ...account, ...patch }, ...gives } });
  await say({}, { refuses: '' });
  const page = await koi.openSettings();
  const problems = [];
  page.on('pageerror', (e) => problems.push(e.message));
  await page.locator('.settings-nav button', { hasText: 'Music' }).click();

  const part = page.getByRole('region', { name: 'Your YouTube playlists' });
  const button = (name) => page.getByRole('button', { name, exact: true });
  const titles = () => page.locator('.ms-row b').allInnerTexts();
  const shows = (what, wanted) =>
    until(what, async () => (await titles()).join() === wanted.join());
  const strip = (text) =>
    until(text, async () =>
      (await page.locator('.ms-strip').allInnerTexts()).join().includes(text),
    );
  const look = async (view) => {
    const wide = await page.evaluate(() =>
      [...document.querySelectorAll('.ms-page, .ms-scroll, .ms-row, .ms-kinds, .ms-menu')]
        .filter(
          (e) => e.scrollWidth > e.clientWidth + 1 || e.getBoundingClientRect().right > innerWidth,
        )
        .map((e) => e.className),
    );
    check(`${view} fits its width ${wide.join(', ')}`, !wide.length);
    if (process.env.HIDDEN_SHOTS) await koi.shot('settings', view.replaceAll(' ', '-'));
    if (!AXE) return;
    await page.evaluate(AXE);
    await page.evaluate(() => {
      const dark = document.documentElement.dataset.theme === 'dark';
      document.body.style.background = dark ? '#0e0820' : '#fdf5f8';
    });
    const found = await page.evaluate(async () => {
      // eslint-disable-next-line no-undef
      const r = await axe.run(document, { resultTypes: ['violations'] });
      return r.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(', ')}`);
    });
    await page.evaluate(() => document.body.style.removeProperty('background'));
    check(`axe finds nothing wrong in ${view} ${found.join('; ')}`, !found.length);
  };

  await part.waitFor();
  await look('signed out');
  await say({ waiting: true });
  await button('Sign in with Google').click();
  await button('Open the page again').waitFor();
  await look('waiting for the sign-in');
  await say({ signedIn: true, name: 'Mei' });
  await part.getByText('Signed in as Mei').waitFor();
  await button('Open Night drive').waitFor();
  await look('signed in');

  await button('Open Night drive').click();
  await shows('its songs', ['Song 2', 'Song 3', 'Song 4', 'Song 5', 'Song 6']);
  await button('More for Song 3').click();
  await look('a song menu');
  await button('Move down').click();
  await shows('it moved down', ['Song 2', 'Song 4', 'Song 3', 'Song 5', 'Song 6']);
  check(
    'the moved song keeps the keyboard',
    await page
      .evaluate(() => document.activeElement.getAttribute('aria-label'))
      .then((label) => label === 'More for Song 3'),
  );
  await page.keyboard.press('Enter');
  await button('Move to the top').click();
  await shows('it moved to the top', ['Song 3', 'Song 2', 'Song 4', 'Song 5', 'Song 6']);
  await button('More for Song 4').click();
  await button('Remove from playlist').click();
  await strip('Removed Song 4.');
  await shows('it is gone', ['Song 3', 'Song 2', 'Song 5', 'Song 6']);
  await page.keyboard.press('Enter');
  await shows('Undo puts it back', ['Song 3', 'Song 2', 'Song 4', 'Song 5', 'Song 6']);
  await button('Play Song 2').click();
  await until('it plays', async () => (await koi.tell('/mock/music', {})).state === 'playing');
  await button('Back').click();
  await button('Open Liked on YouTube').click();
  await button('Add Song 1').waitFor();
  check('liked videos cannot be moved', (await button('More for Song 1').count()) === 0);
  await button('Back').click();

  const box = page.getByRole('textbox', { name: 'Search songs and playlists' });
  await box.fill('song 9');
  await button('Add Song 9').click();
  await look('the add menu');
  await page.locator('.ms-menu').getByRole('button', { name: 'Study', exact: true }).click();
  await strip('Added to Study.');
  await page.getByText('In your playlists', { exact: true }).click();
  await shows('it is found there', ['Song 9']);
  await look('searching own playlists');
  await button('Undo').click();
  await box.fill('song 99');
  await page.getByText('No song in your playlists matches “song 99”.').waitFor();
  await box.fill('');

  await say({ signedIn: true, name: 'Mei' }, { refuses: NOT_ENABLED });
  await page.locator('.settings-nav button', { hasText: 'Lyrics' }).click();
  await page.locator('.settings-nav button', { hasText: 'Music' }).click();
  await button('Open Google’s page').waitFor();
  await look('not switched on');
  await say({ signedIn: true, name: 'Mei' }, { refuses: '' });
  await button('Try again').click();
  await button('Open Study').waitFor();
  await button('Sign out').click();
  await button('Sign in with Google').waitFor();
  await say({ problem: 'Your Google sign-in has run out. Sign in again.' });
  await say({ configured: false });
  await page.locator('.settings-nav button', { hasText: 'Lyrics' }).click();
  await page.locator('.settings-nav button', { hasText: 'Music' }).click();
  await page.getByText('Connect a Google source').waitFor();
  check(`no script errors ${problems.join('; ')}`, !problems.length);
};

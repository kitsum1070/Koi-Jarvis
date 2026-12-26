/**
 * The Music page of Koi's settings, unseen: searching, opening and playing a playlist,
 * previews, keeping and removing, the player, and the page by keyboard.
 *
 *   node scripts/hidden.cjs scripts/music-settings.cjs
 *
 * Set AXE to the path of axe.min.js (axe-core) to run the accessibility check.
 */
const { readFileSync } = require('node:fs');

const LIST = 'https://music.youtube.com/playlist?list=PLmock1';
const AXE = process.env.AXE ? readFileSync(process.env.AXE, 'utf8') : '';

module.exports = async ({ openKoi, check, until }) => {
  const koi = await openKoi({ settings: { theme: process.env.THEME ?? 'dark' } });
  const saved = [
    { name: 'Lofi radio', query: 'lofi' },
    { name: 'Rainy evening', query: LIST },
    { name: 'A song', query: 'https://music.youtube.com/watch?v=song0003' },
  ];
  await koi.tell('/mock/music', { state: { saved, volume: 60 } });
  const page = await koi.openSettings();
  const problems = [];
  page.on('pageerror', (e) => problems.push(e.message));
  await page.locator('.settings-nav button', { hasText: 'Music' }).click();
  await page.waitForSelector('.ms-page');

  const button = (name, exact = true) => page.getByRole('button', { name, exact });
  const text = (selector) => page.locator(selector).innerText();
  const state = () => koi.tell('/mock/music', {});
  const axe = async (view) => {
    if (!AXE) return;
    await page.evaluate(AXE);
    // The panel is a picture, which axe cannot see, so its colour goes behind the page.
    await page.evaluate(() => {
      const dark = document.documentElement.dataset.theme === 'dark';
      document.body.style.background = dark ? '#0e0820' : '#fdf5f8';
    });
    const found = await page.evaluate(async () => {
      // eslint-disable-next-line no-undef
      const r = await axe.run(document, { resultTypes: ['violations'] });
      return r.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(', ')}`);
    });
    check(`axe finds nothing wrong in ${view} ${found.join('; ')}`, !found.length);
  };
  /** Nothing sticks out of the panel or is wider than its place. */
  const fits = async (view) => {
    const wide = await page.evaluate(() =>
      [...document.querySelectorAll('.ms-page, .ms-scroll, .ms-player, .ms-row')]
        .filter(
          (e) => e.scrollWidth > e.clientWidth + 1 || e.getBoundingClientRect().right > innerWidth,
        )
        .map((e) => e.className),
    );
    check(`${view} fits its width ${wide.join(', ')}`, !wide.length);
  };
  const shot = async (name) => {
    await fits(name);
    await axe(name);
  };

  check('the list is there', (await page.locator('.ms-row').count()) === 3);
  await shot('the list');

  await button('Open Rainy evening').click();
  await page.waitForSelector('.ms-about-actions');
  check('a playlist shows its songs', (await page.locator('.ms-row').count()) === 12);
  await button('Play Song 3').click();
  await until('the song', async () => (await text('.ms-now b')) === 'Song 3');
  check('it plays from that song', (await state()).playlist.number === 3);
  check('the song playing is marked', await button('Pause Song 3').isVisible());
  await shot('a playlist');
  await button('Next').click();
  await until('the next song', async () => (await text('.ms-now b')) === 'Song 4');
  await button('Previous').click();
  await until('the song before', async () => (await text('.ms-now b')) === 'Song 3');
  await page
    .getByRole('group', { name: 'Player' })
    .getByRole('button', { name: 'Shuffle' })
    .click();
  await until('shuffle', async () => (await state()).shuffle);

  const place = page.getByRole('slider', { name: 'Place in the song' });
  await place.fill('100');
  await until('the new place', async () => (await state()).position === 100);
  check('the time follows', /^1:4\d/.test(await text('.ms-time')));
  const volume = page.getByRole('slider', { name: 'Volume' });
  const bar = await volume.boundingBox();
  const middle = bar.y + bar.height / 2;
  await page.mouse.move(bar.x + bar.width * 0.6, middle);
  await page.mouse.down();
  await page.mouse.move(bar.x + bar.width * 0.3, middle, { steps: 8 });
  await until('the volume while dragging', async () => (await state()).heard?.at(-1) < 40);
  check('several steps of it', (await state()).heard.length > 2);
  await page.mouse.up();
  await volume.fill('80');
  await until('the volume', async () => (await state()).volume === 80);

  await page.getByRole('textbox', { name: 'Search this playlist' }).fill('song 12');
  check('a playlist can be searched', (await page.locator('.ms-row').count()) === 1);
  await button('Back').click();

  const box = page.getByRole('textbox', { name: 'Search songs and playlists' });
  await box.fill('mock');
  await page.waitForSelector('.ms-kinds');
  await until('songs', async () => (await page.locator('.ms-row').count()) === 12);
  await button('Preview Song 2').click();
  await until('the preview', async () => /^Preview, 1\d s left$/.test(await text('.ms-sample')));
  check('the music waits for it', (await state()).state === 'paused');
  await shot('search');
  await button('Stop the preview').click();
  await until('the music again', async () => (await state()).state === 'playing');

  await button('Keep Song 2').click();
  await until('it is kept', async () => (await state()).saved.length === 4);
  await page.getByText('Playlists', { exact: true }).click();
  await until('playlists', async () => (await page.locator('.ms-row').count()) === 3);
  await page.getByText('Videos', { exact: true }).click();
  await button('Keep this search').click();
  await until('the search is kept', async () => (await state()).saved.length === 5);
  await box.fill('nothing');
  await until('no results', async () =>
    /No videos found/.test(await text('.ms-said[role=status]')),
  );
  await box.fill('offline');
  await until('a problem', async () => page.locator('.ms-said.error').isVisible());
  await box.press('Escape');
  check('Escape empties the search first', (await box.inputValue()) === '');

  await button('More for Song 2').click();
  await page.locator('.ms-menu:popover-open').waitFor();
  await page.keyboard.press('Escape');
  check(
    'Escape closes only the menu',
    (await page.locator('.ms-menu:popover-open').count()) === 0 &&
      (await page.locator('.ms-page').isVisible()),
  );
  await button('More for Song 2').click();
  await button('Remove').click();
  await until('it is gone', async () => (await state()).saved.length === 4);
  await page.keyboard.press('Enter');
  await until('Undo has the keyboard', async () => (await state()).saved.length === 5);

  await box.fill(LIST);
  await page.waitForSelector('.ms-about-actions');
  check('a pasted playlist link opens it', (await text('.ms-about h3')) === 'Rainy evening');
  check(`no script errors ${problems.join('; ')}`, !problems.length);
};

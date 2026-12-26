/**
 * The short check that `node scripts/hidden.cjs` runs, and an example of a steps file:
 * settings open on the monitor Koi is on, a changed setting is saved, the lyrics go to
 * a second monitor and come back when it is unplugged, and the dashboard answers.
 */
const TWO = [
  { id: 1, label: 'Desk', width: 1920, height: 1080 },
  { id: 2, label: 'Laptop', x: 1920, y: 200, width: 1280, height: 720, scale: 1.5 },
];

module.exports = async ({ openKoi, openDashboard, check, sleep, until }) => {
  const koi = await openKoi({ monitors: TWO });
  const at = async (name) => (await koi.windows()).find((w) => w.name === name);

  // Dragged to the other monitor, she is drawn at its scaling and settings open there.
  const her = await koi.window('koi');
  const from = await koi.where('koi', '.sprite-row');
  check(
    'a press on her lands on her',
    (await koi.pointer.drag(from, { x: 2500, y: 700 })) === 'koi',
  );
  check('she went to the laptop', (await at('koi')).monitor === 'Laptop');
  check('at its scaling', (await her.evaluate(() => devicePixelRatio)) === 1.5);
  const settings = await koi.openSettings();
  check('settings open on the laptop', (await at('settings')).monitor === 'Laptop');

  await settings.getByText('Dark', { exact: true }).click();
  const theme = () => her.evaluate(() => window.buddy.getSettings().then((s) => s.theme));
  check(
    'the theme is saved',
    await until('the dark theme', async () => (await theme()) === 'dark'),
  );

  await settings.locator('.settings-nav button', { hasText: 'Lyrics' }).click();
  await koi.tell('/mock/lyrics', { status: 'playing', positionMs: 2000 });
  await settings.locator('.ls-seg label', { hasText: 'Desk' }).click();
  await sleep(500);
  check('lyrics show on the desk', (await at('lyrics')).monitor === 'Desk');
  const settingsSize = await settings.evaluate(() => `${innerWidth} x ${innerHeight}`);
  const { width, height } = await at('settings');
  check('pages are as large as their windows', settingsSize === `${width} x ${height}`);
  await koi.desktop('two-monitors');
  await koi.setMonitors([{ ...TWO[1], x: 0, y: 0 }]);
  await sleep(500);
  const left = (await koi.windows()).filter((w) => w.visible);
  check(
    'unplugging the desk brings everything to the laptop',
    left.length === 3 && left.every((w) => w.x >= 0 && w.x + w.width <= 1280),
    JSON.stringify(left),
  );
  await koi.clickAway();
  await until('settings to close', async () => !(await at('settings')).visible);
  check('a click elsewhere closes settings', true);
  check('she left the computer alone', (await koi.refused()).length === 0);

  const { page, shot, refused } = await openDashboard({ reply: () => 'All quiet here.' });
  await page.getByRole('textbox').first().fill('Anything new?');
  await page.keyboard.press('Enter');
  await page.getByText('All quiet here.').first().waitFor();
  check('the dashboard answers', true);
  await shot();
  console.log(`     the server was kept from: ${refused().join(', ') || 'nothing'}`);
};

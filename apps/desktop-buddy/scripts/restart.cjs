/**
 * "Restart Jarvis" in the tray, with the real server and two real Kois:
 *
 *   node scripts/hidden.cjs scripts/restart.cjs
 */
const fs = require('node:fs');
const { join } = require('node:path');

const LAUNCHER = 'test-launcher.vbs';

module.exports = async ({ openKoi, openDashboard, check, until, sleep }) => {
  // A reply that takes as long as the test wants.
  let finish = null;
  const dashboard = await openDashboard({
    reply: async (messages) => {
      if (JSON.stringify(messages.at(-1)).includes('slowly'))
        await new Promise((done) => (finish = done));
      return 'All quiet here.';
    },
  });
  const { page, url } = dashboard;
  const server = async () =>
    (await fetch(`${url}/v1/server/restart`).catch(() => null))?.json().catch(() => null);
  const koi = await openKoi({
    url,
    launcher: LAUNCHER,
    settings: { position: { x: 700, y: 600 } },
  });
  const bubble = async (one) => (await one.window('koi')).locator('body').innerText();
  const launched = async (one) => (await one.refused()).filter((r) => r.what === 'program');
  const at = async (one) => (await one.windows()).find((w) => w.name === 'koi');

  const labels = (await koi.menu('tray')).map((i) => i.label);
  check(
    'Restart Jarvis is between Close Koi and Quit Jarvis',
    labels.slice(-3).join() === 'Close Koi,Restart Jarvis,Quit Jarvis',
    labels.join(),
  );

  // Refused: a settings file that a new start could not read.
  const config = join(dashboard.home, 'config.toml');
  const good = fs.readFileSync(config, 'utf8');
  const first = (await server()).instance;
  fs.writeFileSync(config, `${good}\n[broken`);
  await koi.pick('tray', 'Restart Jarvis');
  await until('the reason', async () => (await bubble(koi)).includes('config.toml has a mistake'));
  await koi.shot('koi', 'refused');
  check('a broken settings file: she says why', true);
  await sleep(1500);
  check(
    'and both stay as they were',
    !koi.closed && (await server()).instance === first && (await launched(koi)).length === 0,
  );
  fs.writeFileSync(config, good);

  // A reply is being written: the question.
  const ask = async (one, text) => {
    const box = (await one.window('koi')).locator('textarea');
    await box.evaluate((el) => el.focus());
    await box.fill(text);
    await box.press('Enter');
  };
  const questions = async () => (await koi.refused()).filter((r) => r.what === 'dialog');
  await ask(koi, 'Tell me slowly.');
  await until('the reply to start', () => finish);
  await koi.answerWith(2);
  await koi.pick('tray', 'Restart Jarvis');
  await until('the question', async () => (await questions()).length === 1);
  const [{ details }] = await questions();
  check(
    'while a reply is being written she asks',
    details[1].includes('A reply is being written.'),
  );
  await sleep(1500);
  check('Cancel leaves it', !(await server()).waiting && (await server()).instance === first);

  // The restart itself, once the reply is there.
  const before = await at(koi);
  await page.getByRole('textbox').first().fill('Half a message');
  await koi.answerWith(0);
  await koi.pick('tray', 'Restart Jarvis');
  await until('the server to wait', async () => (await server()).waiting);
  await sleep(1500);
  const waited = (await server()).instance === first && (await launched(koi)).length === 0;
  check('Restart when finished waits for the reply', waited);
  finish();
  const [started] = await until(
    'the launcher',
    async () => {
      const all = await launched(koi);
      return all.length > 0 && all;
    },
    30_000,
  );
  check(
    'she has the launcher open a new Koi',
    started.details.join() === `wscript.exe,${LAUNCHER},koi`,
    started.details.join(),
  );
  check('and stays until that one is there', !koi.closed && (await at(koi)).visible);
  await koi.shot('koi', 'restarting');

  const next = await openKoi({
    replaces: koi,
    launcher: LAUNCHER,
    env: { OPENJARVIS_STARTING: '1' },
  });
  await until('the old Koi to close', () => koi.closed);
  check('the old Koi closed for the new one', true);
  const after = await at(next);
  check('in the same place', before.x === after.x && before.y === after.y, JSON.stringify(after));
  check('without taking the keyboard', !after.focused);
  await until('Jarvis', async () => (await bubble(next)).includes('Jarvis is ready.'), 120_000);
  await next.shot('koi', 'restarted');
  const second = (await server()).instance;
  check('a new server answers', second !== first);

  await sleep(3000);
  check(
    'the dashboard is still open with what was typed',
    (await page.getByRole('textbox').first().inputValue()) === 'Half a message',
  );
  await ask(next, 'Are you there?');
  await until('her answer', async () => (await bubble(next)).includes('All quiet here.'), 60_000);
  check('the new Koi gets answers from the new server', true);
};

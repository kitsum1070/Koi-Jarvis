/**
 * Checks, in the built app and against the stand-in Jarvis, that a message that
 * fails is not lost, that every reminder that comes due can be read and snoozed, that a
 * reply shows while it is written and can be stopped, and that "Starting Jarvis" stays up until Jarvis is there.
 *
 *   node scripts/messages-reminders.cjs
 *
 * Muted, with a throwaway profile. Saves screenshots to %TEMP% (buddy-msg-*.png) and
 * exits with 1 if a check fails. It takes about a minute, as it waits for replies
 * to fade. Set AXE to the path of axe.min.js to check the bubble with axe as well.
 */
const { electron } = require('./hidden.cjs');
const { mkdtempSync, readFileSync, rmSync, writeFileSync } = require('node:fs');
const { join } = require('node:path');
const { tmpdir } = require('node:os');
const { createMock } = require('./mock-jarvis.cjs');

const BOX = '.input-panel textarea';
let failed = 0;

function check(name, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) failed += 1;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}`);
  if (!ok) console.log(`     got  ${JSON.stringify(got)}\n     want ${JSON.stringify(want)}`);
}

const listen = (mock, port = 0) =>
  new Promise((resolve) => mock.listen(port, '127.0.0.1', () => resolve(mock.address().port)));

/** A stand-in on `port` that can be stopped, dropping the connections it has. */
async function startMock(port) {
  const mock = createMock();
  const sockets = new Set();
  mock.on('connection', (s) => sockets.add(s));
  await listen(mock, port);
  return {
    stop: () =>
      new Promise((resolve) => {
        mock.close(resolve);
        for (const s of sockets) s.destroy();
      }),
  };
}

/** Her app on a profile of its own, and what the checks do in it. */
async function launch(port, settings, run, env = {}) {
  const profile = mkdtempSync(join(tmpdir(), 'buddy-profile-'));
  const url = `http://127.0.0.1:${port}`;
  writeFileSync(
    join(profile, 'settings.json'),
    JSON.stringify({ settingsVersion: 3, jarvisUrl: url, ...settings }),
  );
  const app = await electron.launch({
    args: ['.', '--mute-audio', ...(process.platform === 'linux' ? ['--no-sandbox'] : [])],
    cwd: join(__dirname, '..'),
    env: {
      ...process.env,
      OPENJARVIS_URL: url,
      OPENJARVIS_STARTING: '',
      BUDDY_USER_DATA: profile,
      ...env,
    },
  });
  try {
    const page = await app.firstWindow();
    await page.waitForSelector('.sprite');
    const koi = {
      page,
      post: (path, data) => fetch(url + path, { method: 'POST', body: JSON.stringify(data) }),
      log: async () => (await fetch(`${url}/mock/log`)).json(),
      text: () => page.locator('.bubble-text').textContent(),
      notes: () => page.locator('.bubble .bubble-note').allTextContents(),
      buttons: () => page.locator('.bubble button').allTextContents(),
      press: (name) => page.locator('.bubble').getByRole('button', { name, exact: true }).click(),
      focused: () =>
        page.evaluate(() => {
          const el = document.activeElement;
          return el?.getAttribute('aria-label') ?? el?.textContent ?? '';
        }),
      ask: async (message) => {
        await page.fill(BOX, message);
        await page.press(BOX, 'Enter');
      },
      answered: () =>
        page.waitForFunction(
          () => document.querySelector('.input-panel')?.getAttribute('data-busy') === 'false',
        ),
      due: async (text, note = 'Due 16:30', id = 1) => {
        const body = JSON.stringify({ id, origin: id, text, note });
        // Her socket may still be connecting just after she opens.
        for (let i = 0; i < 50; i++) {
          const res = await fetch(`${url}/mock/reminder`, { method: 'POST', body });
          if ((await res.json()).listeners > 0) break;
          await page.waitForTimeout(100);
        }
        await page.waitForTimeout(150);
      },
      shot: async (name) => {
        await page.waitForTimeout(250);
        await page.screenshot({
          path: join(tmpdir(), `buddy-msg-${name}.png`),
          omitBackground: true,
        });
      },
      /** What axe finds wrong in her bubble, when AXE is set. */
      axe: async (name) => {
        if (!process.env.AXE) return;
        await page.evaluate(readFileSync(process.env.AXE, 'utf8'));
        const wrong = await page.evaluate(async () => {
          const result = await globalThis.axe.run('.bubble');
          return result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.html).join(' ')}`);
        });
        check(`axe: ${name}`, wrong, []);
      },
    };
    await run(koi);
  } finally {
    await app.close();
    rmSync(profile, { recursive: true, force: true });
  }
}

async function reminders(koi) {
  const { page } = koi;
  await koi.due('Take the bins out', 'Was due at 07:30 (Jarvis was not running)', 1);
  await koi.due('Call the dentist', 'Due 16:30', 2);
  check('two due together: the newest shows', await koi.text(), 'Reminder: Call the dentist');
  check('with when it was due and a count', await koi.notes(), ['Due 16:30', 'Snooze', '1 of 2']);
  await koi.axe('reminder');
  await koi.shot('two-reminders');
  await koi.press('Next');
  check('Next shows the other', await koi.text(), 'Reminder: Take the bins out');
  await koi.shot('late-reminder');

  // The pointer is still on the bubble, so a new one waits its turn.
  await koi.due('Turn the oven off', '', 3);
  check('one in use is not swapped', await koi.text(), 'Reminder: Take the bins out');
  check('only the count changes', (await koi.notes()).at(-1), '3 of 3');
  await page.locator('.bubble').getByRole('button', { name: 'Dismiss' }).dblclick();
  await page.waitForTimeout(200);
  check('a double-click dismisses one', (await koi.notes()).at(-1), '1 of 2');
  check('then the new one shows', await koi.text(), 'Reminder: Turn the oven off');

  await page.mouse.move(1, 1);
  await koi.ask('hello');
  await koi.answered();
  check(
    'a reply comes first',
    await koi.text(),
    'Hello! Jarvis is listening. What shall we do today?',
  );
  check('and offers the reminders', (await koi.buttons()).includes('Show 2 reminders'), true);
  await koi.shot('reply-over-reminders');
  await page.waitForFunction(
    () => document.querySelector('.bubble-text')?.textContent?.startsWith('Reminder:'),
    null,
    { timeout: 20_000 },
  );
  check('they come back once it fades', await koi.text(), 'Reminder: Turn the oven off');

  await page.reload();
  await page.waitForSelector('.bubble.show');
  check('a reloaded page still has them', await koi.notes(), ['Snooze', '1 of 2']);

  await koi.ask('hello');
  await koi.answered();
  await page.keyboard.press('Shift+Tab');
  check('by keyboard: the way back', await koi.focused(), 'Show 2 reminders');
  await page.keyboard.press('Enter');
  await page.waitForTimeout(100);
  check('leads to Dismiss', await koi.focused(), 'Dismiss');
  await koi.shot('keyboard');
  await page.keyboard.press('Enter');
  await page.waitForTimeout(100);
  check(
    'which stays put for the next',
    [await koi.focused(), await koi.text()],
    ['Dismiss', 'Reminder: Call the dentist'],
  );
  await page.keyboard.press('Enter');
  await page.waitForTimeout(100);
  check('and hands over to the box after the last', await koi.focused(), 'Message');
  check('with the bubble gone', await page.locator('.bubble.show').count(), 0);
}

/** Several that were too old to show come as one, without a number to snooze. */
async function missed(koi) {
  const { page } = koi;
  await koi.due('Call the dentist', 'Due 16:30', 1);
  await koi.post('/mock/reminder', {
    text: '4 reminders were missed while Jarvis or the PC was off.',
    note: 'pay the rent, ring the landlord, water the plants and 1 more',
    missed: 4,
  });
  await page.waitForFunction(() =>
    document.querySelector('.bubble-text')?.textContent?.startsWith('4 reminders were missed'),
  );
  const buttons = await koi.buttons();
  check('missed ones: the way to them', buttons.includes('Show them'), true);
  check('and nothing to snooze', buttons.includes('10 min'), false);
  check('and it all fits', await fits(koi), {
    inView: true,
    buttonsInside: true,
    textHeight: true,
  });
  await koi.axe('missed');
  await koi.shot('missed');
  const summary =
    'Today, Tue 22 Dec\n10:00 Lecture\nDue today: Hand in essay\nLight rain, 6 to 11°C';
  await koi.post('/mock/summary', { text: 'An older one', note: 'Morning summary' });
  await koi.post('/mock/summary', { text: summary, note: 'Morning summary' });
  await page.mouse.move(1, 1);
  while ((await koi.text()) !== summary) await koi.press('Next');
  check('the morning summary shows once, in its own words', await koi.notes(), [
    'Morning summary',
    '1 of 3',
  ]);
  check(
    'on lines of its own',
    await page.evaluate(() => document.querySelector('.bubble-text').clientHeight >= 4 * 16),
    true,
  );
  await koi.shot('summary');
  await koi.press('Dismiss');
  while (!(await koi.text()).startsWith('4 reminders')) await koi.press('Next');
  await koi.press('Dismiss');
  check('dismissing it leads to the next', await koi.text(), 'Reminder: Call the dentist');
}

async function snooze(koi) {
  const { page } = koi;
  await koi.due('Call the dentist', 'Due 16:30', 11);
  await koi.press('10 min');
  await page.waitForFunction(() =>
    document.querySelector('.bubble-text')?.textContent?.startsWith('Snoozed until'),
  );
  check('snoozing the only one says until when', (await koi.buttons()).length, 0);
  await koi.shot('snoozed');
  check('Jarvis was asked for ten minutes', await koi.log(), [{ later: 11, minutes: 10 }]);

  await koi.due('Take the bins out', 'Due 16:30', 12);
  await koi.due('Pills', 'Due 08:00', 13);
  await koi.due('Pills', 'Due 09:00', 13);
  await page.mouse.move(1, 1);
  await page.waitForFunction(
    () => document.querySelector('.bubble-text')?.textContent === 'Reminder: Pills',
    null,
    { timeout: 20_000 },
  );
  check('a repeating one waits once', await koi.notes(), ['Due 09:00', 'Snooze', '1 of 2']);
  await page.locator('.bubble').getByRole('button', { name: '1 hour' }).focus();
  await page.keyboard.press('Enter');
  await page.waitForTimeout(200);
  check('then the next one shows', await koi.text(), 'Reminder: Take the bins out');
  check('with the keyboard on Dismiss', await koi.focused(), 'Dismiss');
  check('Jarvis was asked for an hour', (await koi.log()).at(-1), { later: 13, minutes: 60 });

  await koi.due('Lost one', 'Due 16:30', 404);
  await page.keyboard.press('Tab');
  await page.mouse.move(1, 1);
  while ((await koi.text()) !== 'Reminder: Lost one') await koi.press('Next');
  await koi.press('Tomorrow');
  await page.waitForTimeout(200);
  check('one Jarvis cannot snooze stays', await koi.text(), 'Reminder: Lost one');
  check('and says why', (await koi.notes()).includes('Reminder not found.'), true);
  await koi.axe('snooze refused');
  await koi.shot('snooze-refused');

  await koi.post('/mock/snoozed', { origin: 404 });
  await page.waitForTimeout(200);
  check('one snoozed elsewhere goes', await koi.text(), 'Reminder: Take the bins out');

  await koi.due('Slow one', 'Due 16:30', 500);
  await page.mouse.move(1, 1);
  while ((await koi.text()) !== 'Reminder: Slow one') await koi.press('Next');
  await page.locator('.bubble').getByRole('button', { name: '1 hour' }).focus();
  await page.keyboard.press('Enter');
  await page.focus(BOX);
  await page.keyboard.type('buy');
  await page.waitForTimeout(1300);
  await page.keyboard.type(' milk');
  check('a slow snooze leaves the keyboard where it went', await page.inputValue(BOX), 'buy milk');
  check('and the next reminder unread', await koi.text(), 'Reminder: Take the bins out');
}

async function stop(koi) {
  const { page } = koi;
  await koi.ask('think forever');
  await page.waitForSelector('.stop');
  await koi.shot('stop-button');
  await page.waitForTimeout(1200);
  await page.click('.stop');
  await koi.answered();
  check('Stop ends the reply', await koi.text(), 'Stopped.');
  check('and warns that a tool had started', await koi.notes(), [
    'Your message is back in the box. Jarvis may already have done part of it.',
  ]);
  check('with the message back', await page.inputValue(BOX), 'think forever');
  check('in Jarvis too', await koi.log(), [{ stopped: 'think forever' }]);
  await koi.shot('stopped');
  await page.waitForTimeout(100);
  await page.keyboard.type('forever again');
  check('typing replaces it', await page.inputValue(BOX), 'forever again');
  await page.keyboard.press('Enter');
  await page.waitForSelector('.stop');
  await page.keyboard.type('hello');
  await page.waitForTimeout(1200);
  await page.focus('.stop');
  await page.keyboard.press('Escape');
  await koi.answered();
  check('with the keyboard back in the box', await koi.focused(), 'Message');
  check('Escape stops it as well', (await koi.log()).at(-1), { stopped: 'forever again' });
  check('and leaves what was typed', await page.inputValue(BOX), 'hello');
  check('with nothing held back', (await koi.buttons()).length, 0);
  await page.keyboard.press('Enter');
  await koi.answered();
  check(
    'the next message is answered',
    await koi.text(),
    'Hello! Jarvis is listening. What shall we do today?',
  );
  check('with no Stop left', await page.locator('.stop').count(), 0);
}

/** A reply shows while it is written, can be taken back, and keeps what was there when stopped. */
async function live(koi) {
  const { page } = koi;
  const shows = (start) =>
    page.waitForFunction(
      (s) => document.querySelector('.bubble.show .bubble-text')?.textContent?.startsWith(s),
      start,
    );
  await koi.due('Take the bins out');
  await koi.ask('tell me a story');
  await shows('Part 1. The small');
  check('it shows before it is finished', await page.locator('.stop').count(), 1);
  check('with only Stop to press yet', await koi.buttons(), ['Stop']);
  check(
    'and no announcement for every word',
    await page.getAttribute('.bubble', 'aria-live'),
    'off',
  );
  await koi.shot('writing-1');
  const buttonAt = async () => (await page.locator('.bubble button').boundingBox()).y;
  const before = await buttonAt();
  await page.waitForFunction(() => {
    const text = document.querySelector('.bubble-text');
    return text.scrollHeight > text.clientHeight + 40;
  });
  check('Stop stays where it was', await buttonAt(), before);
  const [start, scrolled] = await page.evaluate(() => {
    const text = document.querySelector('.bubble-text');
    const start = text.scrollTop;
    text.scrollTop = 40;
    return [start, text.scrollTop];
  });
  check('a long one stays at its start', start, 0);
  await koi.shot('writing-2');
  await koi.answered();
  check(
    'and where it was scrolled to once finished',
    await page.evaluate(() => document.querySelector('.bubble-text').scrollTop),
    scrolled,
  );
  check('then it can be used', await koi.buttons(), ['Copy', 'Translate', 'Show reminder']);
  check('and is read out', await page.getAttribute('.bubble', 'aria-live'), null);
  const copy = page.locator('.bubble-copy');
  const copyShows = () => copy.evaluate((el) => getComputedStyle(el).opacity === '1');
  const bubbleAt = () => page.locator('.bubble').boundingBox();
  await page.mouse.move(1, 1);
  const unhovered = await bubbleAt();
  check('Copy is out of sight', await copyShows(), false);
  await page.locator('.bubble-text').hover();
  check('until the pointer is on the bubble', await copyShows(), true);
  check('which moves nothing', await bubbleAt(), unhovered);
  await copy.click();
  await page.waitForFunction(
    () => document.querySelector('.bubble-copy')?.textContent === 'Copied',
  );
  check('it says so once copied', await bubbleAt(), unhovered);
  check(
    'and has copied the whole reply',
    await page.evaluate(() => navigator.clipboard.readText()),
    await koi.text(),
  );
  await page.mouse.move(1, 1);
  check('it goes with the pointer', await copyShows(), false);
  await page.press(BOX, 'Shift+Tab');
  check('the keyboard brings it back', await copyShows(), true);
  await page.focus(BOX);
  await koi.shot('written');

  await koi.ask('claim something');
  await shows('I have added');
  await page.waitForFunction(
    () => !document.querySelector('.bubble-text')?.textContent?.startsWith('I have'),
  );
  check('what Jarvis takes back goes', await koi.text(), 'Reminder: Take the bins out');
  await koi.answered();
  check('for the reply that counts', await koi.text(), 'I could not add milk to your list.');

  await koi.ask('ramble on');
  await shows('And another thing, while');
  await koi.press('Stop');
  await koi.answered();
  const kept = await koi.text();
  check('what was written stays after Stop', kept.startsWith('And another thing'), true);
  check('and says that it was stopped', await koi.notes(), [
    'You stopped me here. Your message is back in the box.',
  ]);
  check('in Jarvis too', await koi.log(), [{ stopped: 'ramble on' }]);
  await koi.shot('stopped-halfway');
  await page.waitForTimeout(400);
  check('with nothing added afterwards', await koi.text(), kept);
}

async function starting(koi, startMock) {
  const { page } = koi;
  // One reminder still waits from before Jarvis closed.
  const before = await startMock();
  await koi.due('Take the bins out');
  await before.stop();
  await koi.ask('hello');
  await koi.answered();
  await koi.press('Start Jarvis');
  await page.mouse.move(1, 1);
  await page.waitForTimeout(16_000);
  check(
    '"Starting Jarvis" is still up after 16 seconds',
    await page.locator('.bubble.show').count(),
    1,
  );
  check('in words', await koi.text(), 'Starting Jarvis. This can take a minute...');
  check('with nothing to stop', await page.locator('.stop').count(), 0);
  await koi.shot('starting');
  await startMock();
  await koi.answered();
  check('until Jarvis is ready', await koi.text(), 'Jarvis is ready.');
}

async function failures(koi) {
  const { page } = koi;
  await koi.ask('this will fail');
  await koi.answered();
  check('a failed reply gives the message back', await page.inputValue(BOX), 'this will fail');
  check('and says so', await koi.notes(), ['Your message is back in the box.']);
  await koi.ask('cut this one off');
  await koi.answered();
  check(
    'a reply cut off is an error',
    await koi.text(),
    'Jarvis stopped before finishing its reply.',
  );
  check('with a warning before sending again', await koi.notes(), [
    'Your message is back in the box. Jarvis may already have acted on it, so check before you send it again.',
  ]);
  await koi.axe('error');
  await koi.shot('cut-off');
  await koi.ask('hello');
  await koi.answered();
  check('a message that worked leaves the box empty', await page.inputValue(BOX), '');
}

async function offline(koi, startMock) {
  const { page } = koi;
  await koi.ask('add milk to the shopping list');
  await koi.answered();
  check('offline: says so', await koi.text(), "Jarvis isn't running.");
  check('and gives the message back', await page.inputValue(BOX), 'add milk to the shopping list');
  await koi.shot('offline');
  await startMock();
  await koi.press('Start Jarvis');
  await koi.answered();
  check(
    'it is still there once Jarvis runs',
    await page.inputValue(BOX),
    'add milk to the shopping list',
  );

  await koi.ask('slow and fail');
  await page.fill(BOX, 'something new');
  await koi.answered();
  check('what was typed meanwhile stays', await page.inputValue(BOX), 'something new');
  await koi.shot('kept');
  await koi.press('Put my message back');
  check('the message goes above it', await page.inputValue(BOX), 'slow and fail\nsomething new');
  check('with the keyboard in the box', await koi.focused(), 'Message');
}

/** Whether the whole bubble is in view, with its buttons inside it and room for its text. */
async function fits({ page }) {
  await page.waitForTimeout(400);
  return page.evaluate(() => {
    const bubble = document.querySelector('.bubble').getBoundingClientRect();
    const buttons = [...document.querySelectorAll('.bubble button')].map((b) =>
      b.getBoundingClientRect(),
    );
    return {
      inView:
        bubble.top >= 0 &&
        bubble.left >= 0 &&
        bubble.right <= innerWidth &&
        bubble.bottom <= innerHeight,
      buttonsInside: buttons.every((b) => b.bottom <= bubble.bottom && b.right <= bubble.right),
      textHeight: document.querySelector('.bubble-text').clientHeight >= 32,
    };
  });
}

async function main() {
  const first = createMock();
  const second = createMock();
  const spare = createMock();
  const port = await listen(first);
  const port2 = await listen(second);
  // A port nothing listens on yet: Jarvis is not running there until startMock.
  const probe = createMock();
  const port3 = await listen(probe);
  await new Promise((resolve) => probe.close(resolve));
  const probe2 = createMock();
  const port4 = await listen(probe2);
  await new Promise((resolve) => probe2.close(resolve));

  await launch(port, {}, reminders);
  await launch(await listen(createMock()), {}, missed);
  await launch(await listen(createMock()), {}, snooze);
  await launch(await listen(createMock()), {}, stop);
  await launch(await listen(createMock()), {}, live);
  await launch(port2, {}, failures);
  await launch(port3, {}, (koi) => offline(koi, () => listen(spare, port3)));
  // In place of the real server, which this would otherwise start.
  const idle = JSON.stringify([process.execPath, '-e', '0']);
  await launch(port4, {}, (koi) => starting(koi, () => startMock(port4)), {
    OPENJARVIS_CLI: idle,
  });
  for (const [name, settings] of [
    ['small-dark', { spriteScale: 2, theme: 'dark' }],
    ['large', { spriteScale: 6 }],
    ['top', { position: { x: 600, y: 130 } }],
  ]) {
    await launch(port, settings, async (koi) => {
      const all = { inView: true, buttonsInside: true, textHeight: true };
      await koi.due('Send the signed tenancy form back to the letting agent before they close');
      await koi.due(
        'Ring the surgery about the repeat prescription, and ask whether it can be posted',
        'Was due at 16:30 on Mon 21 Dec (Jarvis was not running)',
        2,
      );
      check(`a long reminder fits: ${name}`, await fits(koi), all);
      await koi.shot(name);
      // The fullest bubble there is: an error, a warning and every button.
      await koi.ask('cut this one off');
      await koi.page.fill(BOX, 'something new');
      await koi.answered();
      check(`a kept message over reminders fits: ${name}`, await fits(koi), all);
      await koi.shot(`${name}-full`);
    });
  }
  if (failed) console.log(`${failed} failed`);
  process.exit(failed ? 1 : 0);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});

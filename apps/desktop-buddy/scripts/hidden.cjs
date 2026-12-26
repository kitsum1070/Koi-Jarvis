/**
 * Runs the real Koi and the real dashboard with nothing on the screen, for tests.
 *
 *   node scripts/hidden.cjs              the short check in hidden-check.cjs
 *   node scripts/hidden.cjs steps.cjs    your own steps
 *
 * A steps file exports one function, which gets everything below:
 *
 *   module.exports = async ({ openKoi, openDashboard, check }) => {
 *     const koi = await openKoi({ monitors: [{ width: 1920, height: 1080 }] });
 *     ...
 *   };
 *
 * scripts/README.md is the guide, with what this cannot show. hidden-koi.cjs is what
 * keeps Koi off the desktop, hidden-jarvis.py does the same for the server.
 */
const { chromium, _electron } = require('playwright');
const { spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const { homedir, tmpdir } = require('node:os');
const { isAbsolute, join, relative, resolve } = require('node:path');
const { createMock } = require('./mock-jarvis.cjs');

const APP = join(__dirname, '..');
const REPO = join(APP, '..', '..');
const BUILD = join(APP, 'node_modules', '.cache', 'hidden-koi');
const WINDOWS = process.platform === 'win32';
const LONGEST_MS = 20 * 60_000;
const ONE_MONITOR = [{ width: 1920, height: 1080 }];

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
const temporary = (name) => fs.mkdtempSync(join(tmpdir(), name));
const loopback = (server, port = 0) =>
  new Promise((done, failed) => {
    server.once('error', failed);
    server.listen(port, '127.0.0.1', () => done(`http://127.0.0.1:${server.address().port}`));
  });

async function until(what, get, ms = 10_000) {
  for (const end = Date.now() + ms; ; await sleep(50)) {
    const found = await get();
    if (found) return found;
    if (Date.now() > end) throw new Error(`Waited ${ms / 1000} s for ${what}.`);
  }
}

// ---------- closing what was started, also after a crash ----------

let keeper = null;

/**
 * A process of its own that ends what is written to it once this one is gone, however
 * that happened: its input closes with this process.
 */
function keep(line) {
  if (!keeper) {
    keeper = spawn(process.execPath, [__filename, '--keeper', String(process.pid)], {
      stdio: ['pipe', 'ignore', 'ignore'],
      detached: true,
      windowsHide: true,
    });
    keeper.unref();
    keeper.stdin.unref();
    keeper.stdin.on('error', () => {});
  }
  keeper.stdin.write(`${JSON.stringify(line)}\n`);
}

function endTree(pid) {
  if (WINDOWS) {
    spawnSync('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true });
    return;
  }
  for (const target of [-pid, pid]) {
    try {
      process.kill(target, 'SIGKILL');
    } catch {
      // It has ended.
    }
  }
}

async function removeFolder(folder) {
  // Windows holds on to the files of a process for a moment after it has ended.
  await fs.promises
    .rm(folder, { recursive: true, force: true, maxRetries: 20, retryDelay: 250 })
    .catch(() => {});
}

async function keeperMain(testPid) {
  const running = new Set();
  const folders = new Set();
  let rest = '';
  process.stdin.on('data', (chunk) => {
    const lines = (rest + chunk).split('\n');
    rest = lines.pop();
    for (const line of lines) {
      const { started, ended, folder } = JSON.parse(line);
      if (started) running.add(started);
      if (ended) running.delete(ended);
      if (folder) folders.add(folder);
    }
  });
  // A test that hangs is ended too, without its tree: this process is part of that.
  const tooLong = setTimeout(() => process.kill(testPid, 'SIGKILL'), LONGEST_MS);
  await new Promise((done) => process.stdin.once('close', done));
  clearTimeout(tooLong);
  for (const pid of running) endTree(pid);
  for (const folder of folders) await removeFolder(folder);
}

/** Notes a process that has to be gone at the end. */
function watch(child, pid = child.pid) {
  keep({ started: pid });
  child.once('exit', () => keep({ ended: pid }));
}

/** A folder in the temporary folder that is removed at the end. */
function throwaway(name) {
  const folder = temporary(name);
  keep({ folder });
  return folder;
}

// ---------- never the user's own Jarvis ----------

/** The ports that belong to the user's Jarvis: the usual one, and where it runs now. */
function ownPorts() {
  const home = process.env.OPENJARVIS_HOME || join(homedir(), '.openjarvis');
  const ports = ['8000'];
  try {
    ports.push(String(JSON.parse(fs.readFileSync(join(home, 'server.json'), 'utf8')).port));
  } catch {
    // No server is registered.
  }
  return ports;
}

function refuseOwnJarvis(address) {
  let url;
  try {
    url = new URL(address);
  } catch {
    throw new Error(`Koi stays closed: no address for a test Jarvis ("${address ?? ''}").`);
  }
  if (!['127.0.0.1', 'localhost'].includes(url.hostname) || !url.port)
    throw new Error(`Koi stays closed: ${address} is not a test Jarvis on this computer.`);
  if (ownPorts().includes(url.port))
    throw new Error(`Koi stays closed: ${address} is the user's own Jarvis.`);
  return url.host;
}

function refuseOwnProfile(folder) {
  const inside = folder && relative(fs.realpathSync(tmpdir()), fs.realpathSync(folder));
  if (!inside || inside.startsWith('..') || isAbsolute(inside))
    throw new Error('Koi stays closed: her profile has to be in the temporary folder.');
}

// ---------- Koi ----------

function newest(folder) {
  return Math.max(
    ...fs
      .readdirSync(folder, { recursive: true, withFileTypes: true })
      .filter((f) => f.isFile())
      .map((f) => fs.statSync(join(f.parentPath, f.name)).mtimeMs),
  );
}

/** Her source as it is now, built apart from `out`, which the user's own Koi runs from. */
function build() {
  const main = join(BUILD, 'main', 'index.js');
  const page = join(BUILD, 'renderer', 'index.html');
  const source = Math.max(newest(join(APP, 'src')), newest(join(APP, 'assets')));
  if (fs.existsSync(page) && fs.statSync(page).mtimeMs > source) return main;
  const cli = join(APP, 'node_modules', 'electron-vite', 'bin', 'electron-vite.js');
  const done = spawnSync(process.execPath, [cli, 'build', '--outDir', BUILD], {
    cwd: APP,
    encoding: 'utf8',
    windowsHide: true,
  });
  if (done.status !== 0) throw new Error(`Koi did not build.\n${done.stdout}${done.stderr}`);
  return main;
}

/**
 * `electron.launch` as Playwright has it, but hidden. The other scripts here use this one,
 * so they need the same two things: OPENJARVIS_URL for a test Jarvis and a profile in
 * BUDDY_USER_DATA. `monitors` are the pretend ones, the main one first.
 */
async function launch({
  args = ['.'],
  env = process.env,
  monitors = ONE_MONITOR,
  launcher = '',
  ...options
}) {
  const profile = env.BUDDY_USER_DATA;
  refuseOwnProfile(profile);
  const allow = [refuseOwnJarvis(env.OPENJARVIS_URL)];
  const saved = join(profile, 'settings.json');
  if (fs.existsSync(saved)) {
    const { jarvisUrl } = JSON.parse(fs.readFileSync(saved, 'utf8'));
    if (jarvisUrl) allow.push(refuseOwnJarvis(jarvisUrl));
  }
  const linux = process.platform === 'linux' ? ['--no-sandbox', '--ozone-platform=headless'] : [];
  const app = await _electron.launch({
    ...options,
    cwd: APP,
    args: [
      '-r',
      join(__dirname, 'hidden-koi.cjs'),
      ...args.map((a) => (a === '.' ? build() : a)),
      ...linux,
    ],
    env: {
      ...env,
      ELECTRON_RENDERER_URL: '',
      OPENJARVIS_LAUNCHER: launcher,
      KOI_HIDDEN: JSON.stringify({ allow, monitors, test: process.pid }),
    },
  });
  // On Windows app.process() is the shell that Playwright starts her from.
  watch(app.process(), await app.evaluate(() => process.pid));
  app.context().setDefaultTimeout(10_000);
  // Playwright's own pictures leave the page at 100%, so the scaling is set again after them.
  const wrap = (page) => {
    const take = page.screenshot.bind(page);
    page.screenshot = async (...given) => {
      const png = await take(...given);
      await app.evaluate(() => globalThis.hiddenKoi.rescaleAll());
      return png;
    };
  };
  app.windows().forEach(wrap);
  app.on('window', wrap);
  return app;
}

/**
 * Koi with a profile of her own. `settings` go in her settings file. `url` is a test Jarvis,
 * such as the one of openDashboard(); without it she gets the stand-in of mock-jarvis.cjs,
 * and `koi.tell('/mock/lyrics', {...})` changes what it says. `launcher` gives her menus what
 * the desktop launcher adds; it is not run. `replaces` is the Koi whose place she takes.
 */
async function openKoi({ settings = {}, monitors, url, env = {}, launcher, replaces } = {}) {
  if (replaces) {
    url = replaces.url;
    env = { ...env, OPENJARVIS_REPLACES_KOI: '1' };
  }
  const mock = url ? null : createMock();
  const address = url ?? (await loopback(mock));
  const profile = replaces?.profile ?? throwaway('koi-hidden-');
  if (!replaces)
    fs.writeFileSync(
      join(profile, 'settings.json'),
      JSON.stringify({ settingsVersion: 3, jarvisUrl: address, ...settings }),
    );
  const app = await launch({
    monitors,
    launcher,
    env: { ...process.env, ...env, OPENJARVIS_URL: address, BUDDY_USER_DATA: profile },
  });
  /** One of the functions at the end of hidden-koi.cjs. */
  const inKoi = (name, ...args) =>
    app.evaluate((_electron, [fn, given]) => globalThis.hiddenKoi[fn](...given), [name, args]);
  const windows = () => inKoi('windows');
  const isPage = (page, name) =>
    page.url().startsWith('file:') && (new URL(page.url()).hash.slice(1) || 'koi') === name;
  /** The page of 'koi', 'settings' or 'lyrics', once that window shows. */
  const window = (name) =>
    until(`the ${name} window`, async () => {
      const shows = (await windows()).some((w) => w.name === name && w.visible);
      return shows && app.windows().find((page) => isPage(page, name));
    });

  // The pointer, in screen coordinates. As on Windows, a press goes to the front window
  // that does not let clicks through, and moves reach every window under the pointer.
  let held = null;
  let at = { x: 0, y: 0 };
  const under = async () =>
    (await windows()).filter(
      (w) =>
        w.visible && at.x >= w.x && at.x < w.x + w.width && at.y >= w.y && at.y < w.y + w.height,
    );
  const pageOf = (name) => app.windows().find((page) => isPage(page, name));
  const moveIn = (w) => pageOf(w.name)?.mouse.move(at.x - w.x, at.y - w.y);
  const pointer = {
    move: async (x, y) => {
      at = { x: Math.round(x), y: Math.round(y) };
      await inKoi('setCursor', at.x, at.y);
      if (held) {
        const w = (await windows()).find((o) => o.name === held);
        if (w) await moveIn(w);
        return;
      }
      for (const w of await under()) {
        await moveIn(w);
        if (!w.clickThrough) break;
      }
      // Her page decides where clicks go through once it has seen the pointer.
      await sleep(60);
    },
    down: async () => {
      const w = (await under()).find((o) => !o.clickThrough);
      held = w?.name ?? null;
      await inKoi('focus', held);
      await pageOf(held)?.mouse.down();
      return held;
    },
    up: async () => {
      const page = pageOf(held);
      held = null;
      await page?.mouse.up();
    },
    /** Presses where the pointer is sent; the answer is the window it landed in, or null. */
    click: async (x, y) => {
      await pointer.move(x, y);
      const landed = await pointer.down();
      await pointer.up();
      return landed;
    },
    drag: async (from, to, steps = 12) => {
      await pointer.move(from.x, from.y);
      const landed = await pointer.down();
      for (let i = 1; i <= steps; i++) {
        const part = i / steps;
        await pointer.move(from.x + (to.x - from.x) * part, from.y + (to.y - from.y) * part);
      }
      await pointer.up();
      return landed;
    },
  };

  const koi = {
    app,
    url: address,
    profile,
    /** Whether she has closed. */
    closed: false,
    window,
    windows,
    pointer,
    /** The middle of something in a window, in screen coordinates. */
    where: async (name, selector) => {
      const box = await (await window(name)).locator(selector).first().boundingBox();
      const w = (await windows()).find((o) => o.name === name);
      return { x: w.x + box.x + box.width / 2, y: w.y + box.y + box.height / 2 };
    },
    /** A press on something in another app: whatever has the keyboard loses it. */
    clickAway: () => inKoi('focus', null),
    /** A window dragged by its title bar, or sent elsewhere with Win+Shift+arrow. */
    moveByHand: (name, x, y) => inKoi('moveByHand', name, x, y),
    /** Plugs monitors in or out, or changes them. Keep `id` or the order for the same one. */
    setMonitors: (next) => inKoi('setMonitors', next),
    monitors: () => inKoi('monitors'),
    /** The labels of her right-click menu ('popup', once it is open) or the tray menu ('tray'). */
    menu: (which) => inKoi('menu', which),
    pick: (which, ...path) => inKoi('pick', which, path),
    /** Which button a question gets as its answer from now on, counted from 0. */
    answerWith: (index) => inKoi('answerWith', index),
    shortcut: (key) => inKoi('shortcut', key),
    /** What she tried to do to the computer: notifications, links, programs, other servers. */
    refused: () => inKoi('refused'),
    tell: async (path, data) =>
      (await fetch(address + path, { method: 'POST', body: JSON.stringify(data) })).json(),
    openSettings: async () => {
      // Not with the mouse: her bar hides while the pointer is somewhere else.
      const gear = (await window('koi')).locator('.gear');
      await gear.evaluate((button) => {
        button.focus();
        button.click();
      });
      const page = await window('settings');
      await page.waitForSelector('.settings');
      return page;
    },
    shot: async (name, file) => {
      const path = picture(file ?? `koi-${name}`);
      await window(name);
      fs.writeFileSync(path, Buffer.from(await inKoi('picture', name), 'base64'));
      return path;
    },
    /** The pretend monitors with every window where it is. */
    desktop: async (file = 'koi-desktop') => {
      const drawn = [];
      for (const w of (await windows()).filter((o) => o.visible).reverse())
        drawn.push({ ...w, png: await inKoi('picture', w.name) });
      return drawDesktop(await koi.monitors(), drawn, picture(file));
    },
    close: async () => {
      // Playwright waits for ever for one that has closed by herself.
      if (!koi.closed) await app.close().catch(() => {});
      mock?.closeAllConnections();
      mock?.close();
      if (!koi.replaced) await removeFolder(profile);
    },
  };
  open.add(koi);
  if (replaces) replaces.replaced = true;
  app.on('close', () => (koi.closed = true));
  await (await window('koi')).waitForSelector('.sprite');
  return koi;
}

// ---------- pictures ----------

let pictures = null;
function picture(name) {
  pictures ??= process.env.HIDDEN_SHOTS || temporary('hidden-shots-');
  fs.mkdirSync(pictures, { recursive: true });
  return join(pictures, `${name}.png`);
}

/** A browser without a window. On Windows, Edge will do when Playwright has none of its own. */
async function browser() {
  const options = { headless: true, args: ['--mute-audio'] };
  const found = await chromium
    .launch(options)
    .catch(() => chromium.launch({ ...options, channel: WINDOWS ? 'msedge' : 'chrome' }));
  return found;
}

async function drawDesktop(monitors, windows, path) {
  const left = Math.min(...monitors.map((m) => m.bounds.x));
  const top = Math.min(...monitors.map((m) => m.bounds.y));
  const right = Math.max(...monitors.map((m) => m.bounds.x + m.bounds.width));
  const bottom = Math.max(...monitors.map((m) => m.bounds.y + m.bounds.height));
  const place = (b) =>
    `position:absolute;left:${b.x - left}px;top:${b.y - top}px;width:${b.width}px;height:${b.height}px`;
  const html = [
    ...monitors.map(
      ({ bounds, workArea, scaleFactor, label }) =>
        `<div style="${place(bounds)};background:#4d6a75;outline:2px solid #111;outline-offset:-2px"></div>` +
        `<div style="${place({ ...bounds, y: workArea.y + workArea.height, height: bounds.height - workArea.height })};background:#222;color:#ddd;font:16px/48px sans-serif">&nbsp; ${label}, ${scaleFactor * 100}%</div>`,
    ),
    ...windows.map((w) => `<img style="${place(w)}" src="data:image/png;base64,${w.png}">`),
  ].join('');
  const web = await browser();
  try {
    const page = await web.newPage({ viewport: { width: right - left, height: bottom - top } });
    await page.setContent(`<body style="margin:0;background:#111">${html}</body>`);
    await page.screenshot({ path });
  } finally {
    await web.close();
  }
  return path;
}

// ---------- the dashboard ----------

/**
 * Stands in for Ollama, so that the real server starts and answers at once. `reply` gets
 * the messages and returns the text, or { tool, arguments } to call one of Jarvis's tools. It
 * may be async, for a reply that takes a while.
 */
function standInModel(reply) {
  const model = 'stand-in:latest';
  return http.createServer((req, res) => {
    let body = '';
    req.on('data', (chunk) => (body += chunk));
    req.on('end', async () => {
      const answer = (data) => res.end(`${JSON.stringify(data)}\n`);
      if (req.url === '/api/tags' || req.url === '/api/ps')
        return answer({ models: [{ name: model, model, size: 1, details: {} }] });
      if (req.url === '/api/show')
        return answer({ capabilities: ['completion', 'tools'], details: {}, model_info: {} });
      if (req.url !== '/api/chat') return answer({ version: '0.40.0', done: true, response: '' });
      const asked = JSON.parse(body || '{}');
      const said = await reply(asked.messages ?? []);
      const message =
        typeof said === 'string'
          ? { role: 'assistant', content: said }
          : {
              role: 'assistant',
              content: '',
              tool_calls: [{ function: { name: said.tool, arguments: said.arguments ?? {} } }],
            };
      const counts = { done: true, done_reason: 'stop', prompt_eval_count: 1, eval_count: 1 };
      if (asked.stream === false) return answer({ model, message, ...counts });
      res.write(`${JSON.stringify({ model, message, done: false })}\n`);
      return answer({ model, message: { role: 'assistant', content: '' }, ...counts });
    });
  });
}

/** Without the user's keys, sign-ins and folders. */
function bareEnvironment(home) {
  const kept = Object.entries(process.env).filter(
    ([name]) => !/KEY|TOKEN|SECRET|PASSWORD|^OPENJARVIS_/i.test(name),
  );
  return {
    ...Object.fromEntries(kept),
    HOME: home,
    USERPROFILE: home,
    APPDATA: join(home, 'AppData', 'Roaming'),
    LOCALAPPDATA: join(home, 'AppData', 'Local'),
    OPENJARVIS_HOME: join(home, '.openjarvis'),
    HIDDEN_OWN_HOME: homedir(),
    PYTHONIOENCODING: 'utf-8',
    // Or every empty profile would download the speech model again.
    HF_HUB_OFFLINE: '1',
  };
}

/**
 * The real Jarvis server on an empty profile and a spare port, and its dashboard in a browser
 * without a window. `reply` answers in place of a model; `model` uses that one on the real
 * Ollama instead, which keeps the graphics card busy. `config` is added to config.toml.
 */
async function openDashboard({ reply = () => 'Hello from the test.', model, config = '' } = {}) {
  if (!fs.existsSync(join(REPO, 'src/openjarvis/server/static/index.html')))
    throw new Error('The dashboard is not built. In frontend/, run: npm run build');
  const home = throwaway('jarvis-hidden-');
  const jarvisHome = join(home, '.openjarvis');
  fs.mkdirSync(jarvisHome);
  for (const part of ['Roaming', 'Local'])
    fs.mkdirSync(join(home, 'AppData', part), { recursive: true });
  const ai = model ? null : standInModel(reply);
  const aiUrl = ai ? await loopback(ai) : 'http://127.0.0.1:11434';
  fs.writeFileSync(
    join(jarvisHome, 'config.toml'),
    `[engine]\ndefault = "ollama"\n\n[engine.ollama]\nhost = "${aiUrl}"\n\n${config}\n`,
  );
  // A port that is free now.
  const spare = http.createServer();
  const url = await loopback(spare);
  await new Promise((done) => spare.close(done));
  const port = new URL(url).port;
  refuseOwnJarvis(url);

  const python =
    process.env.JARVIS_PYTHON ||
    join(REPO, '.venv', ...(WINDOWS ? ['Scripts', 'python.exe'] : ['bin', 'python']));
  const args = ['serve', '--host', '127.0.0.1', '--port', port];
  const server = spawn(
    python,
    [join(__dirname, 'hidden-jarvis.py'), ...args, '--model', model ?? 'stand-in:latest'],
    {
      cwd: home,
      env: bareEnvironment(home),
      stdio: ['ignore', 'pipe', 'pipe'],
      detached: !WINDOWS,
      windowsHide: true,
    },
  );
  let output = '';
  /** The servers that took over after a restart. */
  const later = () => [...output.matchAll(/^next server: (\d+)/gm)].map((m) => Number(m[1]));
  for (const stream of [server.stdout, server.stderr])
    stream.on('data', (chunk) => {
      const before = later().length;
      output += chunk;
      for (const pid of later().slice(before)) keep({ started: pid });
    });
  server.on('error', (e) => (output += e.message));
  if (server.pid) watch(server);
  let web = null;
  const dashboard = {
    url,
    home: jarvisHome,
    page: null,
    output: () => output,
    /** What the server tried to do to the computer. */
    refused: () => [...output.matchAll(/^hidden: (.+)$/gm)].map((m) => m[1].trim()),
    shot: async (file = 'dashboard') => {
      const path = picture(file);
      await dashboard.page.screenshot({ path });
      return path;
    },
    close: async () => {
      await web?.close();
      if (server.pid && server.exitCode === null) {
        const ended = new Promise((done) => server.once('exit', done));
        endTree(server.pid);
        await ended;
      }
      for (const pid of later()) {
        endTree(pid);
        keep({ ended: pid });
      }
      ai?.closeAllConnections();
      ai?.close();
      await removeFolder(home);
    },
  };
  open.add(dashboard);
  await until(
    'the Jarvis server',
    async () => {
      if (!server.pid || server.exitCode !== null)
        throw new Error(`The Jarvis server ended.\n${output}`);
      return (await fetch(`${url}/health`).catch(() => null))?.ok;
    },
    120_000,
  );
  web = await browser();
  dashboard.page = await web.newPage({ viewport: { width: 1440, height: 900 } });
  await dashboard.page.goto(url);
  // Until the model is there, a message stays in the box.
  await dashboard.page
    .getByText(model ?? 'stand-in:latest')
    .first()
    .waitFor();
  return dashboard;
}

// ---------- running steps ----------

const open = new Set();
let failed = 0;

function check(what, ok, detail = '') {
  if (!ok) failed += 1;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${what}${!ok && detail ? `  (${detail})` : ''}`);
}

async function main(file) {
  const steps = require(file ? resolve(file) : './hidden-check.cjs');
  try {
    await steps({ openKoi, openDashboard, check, sleep, until });
  } catch (e) {
    failed += 1;
    console.error(e);
  }
  for (const one of open) await one.close();
  if (pictures) console.log(`Pictures: ${pictures}`);
  process.exit(failed ? 1 : 0);
}

module.exports = { electron: { launch }, openKoi, openDashboard };

if (require.main === module) {
  if (process.argv[2] === '--keeper') void keeperMain(Number(process.argv[3]));
  else void main(process.argv[2]);
}

/**
 * Loaded into Koi's main process before her own code (`electron -r`) by hidden.cjs.
 * Her code runs as it is, but nothing of it reaches the desktop:
 *
 * - Her windows are drawn in memory and never shown. Where they are, whether they show
 *   and which one has the keyboard is kept here, as her code would see it on Windows.
 * - The monitors and the mouse pointer are pretend ones.
 * - The tray icon, menus, notifications, shortcut, dialogs, clipboard, links and other
 *   programs are written down in `refused` or kept for the test to use.
 * - She can only reach the Jarvis she was started for.
 *
 * If a window shows on the real screen all the same, she closes at once with code 86.
 * She also closes when the test that started her is gone.
 */
const { EventEmitter } = require('node:events');
const { realpathSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { relative, isAbsolute } = require('node:path');
const Module = require('node:module');
const childProcess = require('node:child_process');
const real = require('electron');

const { app } = real;
/** Ends her at once; `app.exit` and `process.exit` wait for a start that never comes. */
function end(code, why) {
  console.error(why);
  process.reallyExit(code);
}
// Electron would show a message box.
process.on('uncaughtException', (e) => end(85, `Koi closed on an error: ${e?.stack ?? e}`));

const profile = process.env.BUDDY_USER_DATA;
const within = profile ? relative(realpathSync(tmpdir()), realpathSync(profile)) : '';
if (!within || within.startsWith('..') || isAbsolute(within) || !process.env.KOI_HIDDEN)
  end(87, 'Koi stays closed: a hidden start needs a profile in the temporary folder.');
app.setPath('userData', profile);
app.commandLine.appendSwitch('mute-audio');
// Window sizes come out exact, whatever the real monitor is scaled to.
app.commandLine.appendSwitch('force-device-scale-factor', '1');

const { monitors, allow, test } = JSON.parse(process.env.KOI_HIDDEN);
// A test that is killed cannot close her.
setInterval(() => {
  try {
    process.kill(test, 0);
  } catch {
    end(88, 'Koi closed: her test is gone.');
  }
}, 250);
const refused = [];
const refuse = (what, ...details) => {
  refused.push({ what, details: details.filter((d) => typeof d !== 'function').map(String) });
};

/** Stands in for a part of Electron that would reach the desktop: every call is only noted. */
const inert = (name, answers = {}) =>
  new Proxy(answers, {
    get: (own, key) =>
      own[key] ??
      ((...args) => {
        refuse(`${name}.${String(key)}`, ...args);
        return Promise.resolve({ canceled: true, response: 0, filePaths: [] });
      }),
  });

// ---------- monitors and the pointer ----------

const TASKBAR = 48;
let displays = [];
let cursor = { x: 0, y: 0 };

const asDisplay = ({ id, label, x = 0, y = 0, width, height, scale = 1 }, i) => ({
  id: id ?? i + 1,
  label: label ?? `Pretend monitor ${i + 1}`,
  bounds: { x, y, width, height },
  size: { width, height },
  workArea: { x, y, width, height: height - TASKBAR },
  workAreaSize: { width, height: height - TASKBAR },
  scaleFactor: scale,
  rotation: 0,
  internal: false,
});
displays = monitors.map(asDisplay);

const gap = (v, from, size) => Math.max(from - v, 0, v - (from + size - 1));
function nearest({ x, y }) {
  const far = ({ bounds: b }) => gap(x, b.x, b.width) ** 2 + gap(y, b.y, b.height) ** 2;
  return displays.reduce((best, d) => (far(d) < far(best) ? d : best));
}
function matching(r) {
  const side = (a, as, b, bs) => Math.max(0, Math.min(a + as, b + bs) - Math.max(a, b));
  const shared = ({ bounds: b }) =>
    side(r.x, r.width, b.x, b.width) * side(r.y, r.height, b.y, b.height);
  const best = displays.reduce((a, d) => (shared(d) > shared(a) ? d : a));
  return shared(best) ? best : nearest({ x: r.x + r.width / 2, y: r.y + r.height / 2 });
}
const screen = Object.assign(new EventEmitter(), {
  getAllDisplays: () => [...displays],
  getPrimaryDisplay: () => displays[0],
  getDisplayNearestPoint: nearest,
  getDisplayMatching: matching,
  getCursorScreenPoint: () => ({ ...cursor }),
});

// ---------- windows ----------

const RealWindow = real.BrowserWindow;
const { isVisible: reallyVisible, setBounds: reallySize } = RealWindow.prototype;
/** What her code believes of each window. */
const states = new Map();
let focused = null;
let raises = 0;

/** One DevTools command to the page of a window; a window that is just closing has none. */
async function command(w, name, details) {
  const tools = w.webContents.debugger;
  if (!tools.isAttached()) tools.attach();
  return tools.sendCommand(name, details);
}

/** The page is drawn at the scaling of the monitor its window is on. */
function rescale(w, s) {
  const deviceScaleFactor = matching(s.bounds).scaleFactor;
  command(w, 'Emulation.setDeviceMetricsOverride', {
    width: 0,
    height: 0,
    deviceScaleFactor,
    mobile: false,
  }).catch(() => {});
}

function setFocus(w) {
  if (focused === w) return;
  const before = focused;
  focused = w;
  if (before && !before.isDestroyed()) before.emit('blur', {});
  w?.emit('focus', {});
}

function HiddenWindow(options = {}) {
  const w = new RealWindow({
    ...options,
    x: 0,
    y: 0,
    show: false,
    webPreferences: { ...options.webPreferences, offscreen: true, disableDialogs: true },
  });
  const { width = 800, height = 600 } = options;
  // Without a desktop (Linux in the cloud) a new window starts at one pixel.
  reallySize.call(w, { x: 0, y: 0, width, height });
  const area = displays[0].workArea;
  const s = {
    bounds: {
      x: options.x ?? Math.round(area.x + (area.width - width) / 2),
      y: options.y ?? Math.round(area.y + (area.height - height) / 2),
      width,
      height,
    },
    visible: false,
    onTop: options.alwaysOnTop === true,
    clickThrough: false,
    focusable: options.focusable !== false,
    parent: options.parent ?? null,
    raised: 0,
  };
  states.set(w, s);
  const raise = () => {
    s.raised = ++raises;
  };
  const show = (withFocus) => {
    raise();
    if (!s.visible) {
      s.visible = true;
      w.emit('show', {});
    }
    if (withFocus && s.focusable) setFocus(w);
  };
  const place = (next) => {
    const before = s.bounds;
    s.bounds = { ...before, ...next };
    const { x, y, width: wide, height: high } = s.bounds;
    const sized = wide !== before.width || high !== before.height;
    if (sized) reallySize.call(w, { x: 0, y: 0, width: wide, height: high });
    rescale(w, s);
    if (x !== before.x || y !== before.y) w.emit('move', {});
    if (sized) w.emit('resize', {});
  };
  s.own = {
    show: () => show(true),
    showInactive: () => show(false),
    hide: () => {
      if (!s.visible) return;
      s.visible = false;
      if (focused === w) setFocus(null);
      w.emit('hide', {});
    },
    isVisible: () => s.visible,
    focus: () => s.visible && s.focusable && setFocus(w),
    blur: () => focused === w && setFocus(null),
    isFocused: () => focused === w,
    moveTop: raise,
    setAlwaysOnTop: (on) => {
      const changed = s.onTop !== on;
      s.onTop = on;
      if (changed) w.emit('always-on-top-changed', {}, on);
    },
    isAlwaysOnTop: () => s.onTop,
    setIgnoreMouseEvents: (ignore) => {
      s.clickThrough = ignore;
    },
    getBounds: () => ({ ...s.bounds }),
    getNormalBounds: () => ({ ...s.bounds }),
    getContentBounds: () => ({ ...s.bounds }),
    setBounds: place,
    setContentBounds: place,
    getPosition: () => [s.bounds.x, s.bounds.y],
    setPosition: (x, y) => place({ x, y }),
    getSize: () => [s.bounds.width, s.bounds.height],
    getContentSize: () => [s.bounds.width, s.bounds.height],
    setSize: (wide, high) => place({ width: wide, height: high }),
    setContentSize: (wide, high) => place({ width: wide, height: high }),
    isMinimized: () => false,
    isMaximized: () => false,
    isFullScreen: () => false,
  };
  w.on('closed', () => {
    states.delete(w);
    if (focused === w) setFocus(null);
  });
  // A page that has just loaded starts without the scaling and the pretend clipboard.
  w.webContents.on('dom-ready', () => {
    rescale(w, s);
    void w.webContents.executeJavaScript(`(${ownClipboard})()`).catch(() => {});
  });
  if (options.show !== false) show(true);
  return w;
}
HiddenWindow.prototype = RealWindow.prototype;
// On the prototype, so that a test can still wrap them there.
for (const name of [
  ...['show', 'showInactive', 'hide', 'isVisible', 'focus', 'blur', 'isFocused', 'moveTop'],
  ...['setAlwaysOnTop', 'isAlwaysOnTop', 'setIgnoreMouseEvents', 'getBounds', 'getNormalBounds'],
  ...['getContentBounds', 'setBounds', 'setContentBounds', 'getPosition', 'setPosition'],
  ...['getSize', 'getContentSize', 'setSize', 'setContentSize'],
  ...['isMinimized', 'isMaximized', 'isFullScreen'],
])
  RealWindow.prototype[name] = function (...args) {
    return states.get(this)?.own[name](...args);
  };
// On Windows each of these shows the window, or flashes its taskbar button.
for (const name of [
  ...['minimize', 'restore', 'maximize', 'unmaximize', 'setFullScreen', 'setKiosk'],
  ...['moveAbove', 'center', 'flashFrame', 'setSkipTaskbar'],
])
  RealWindow.prototype[name] = (...args) => refuse(`window.${name}`, ...args);
Object.setPrototypeOf(HiddenWindow, RealWindow);
HiddenWindow.getAllWindows = () => RealWindow.getAllWindows();
HiddenWindow.fromWebContents = (c) => RealWindow.fromWebContents(c);
HiddenWindow.fromId = (id) => RealWindow.fromId(id);
HiddenWindow.getFocusedWindow = () => focused;

/** Runs in the page: copying and pasting stay in it, away from the real clipboard. */
function ownClipboard() {
  let text = '';
  const clipboard = {
    writeText: async (next) => {
      text = String(next);
    },
    readText: async () => text,
  };
  Object.defineProperty(navigator, 'clipboard', { value: clipboard, configurable: true });
  addEventListener(
    'keydown',
    (e) => {
      const paste = e.shiftKey && (e.key === 'Insert' || e.key === 'Delete');
      if (paste || (e.ctrlKey && /^(c|x|v|insert)$/i.test(e.key))) e.preventDefault();
    },
    true,
  );
}

// The promise above, checked rather than trusted.
setInterval(() => {
  const shown = real.BaseWindow.getAllWindows().some(
    (w) => reallyVisible.call(w) || !states.has(w),
  );
  if (shown) end(86, 'Koi closed: a window showed on the real screen.');
}, 100);

app.on('web-contents-created', (_e, contents) => {
  contents.setAudioMuted(true);
  contents.openDevTools = (...args) => refuse('openDevTools', ...args);
  contents.print = (...args) => refuse('print', ...args);
  contents.session.setPermissionRequestHandler((_c, permission, answer) => {
    refuse('permission', permission);
    answer(false);
  });
  contents.session.setPermissionCheckHandler(() => false);
});

// ---------- the tray, menus, notifications and the shortcut ----------

let trayMenu = null;
let popup = null;
const shortcuts = new Map();

class HiddenTray extends EventEmitter {
  setContextMenu(menu) {
    trayMenu = menu;
  }
  setToolTip() {}
  setImage() {}
  popUpContextMenu(menu) {
    popup = menu ?? trayMenu;
  }
  destroy() {}
  isDestroyed() {
    return false;
  }
}
class HiddenNotification extends EventEmitter {
  static isSupported() {
    return true;
  }
  constructor(options) {
    super();
    this.options = options;
  }
  show() {
    refuse('notification', this.options?.title, this.options?.body);
  }
  close() {}
}
real.Menu.prototype.popup = function () {
  popup = this;
};
/** The button that the next question gets as its answer. */
let button = 0;
const dialog = inert('dialog', {
  showMessageBox: async (...args) => {
    const { message, detail, buttons } = args.at(-1);
    refuse('dialog', message, detail, buttons[button]);
    return { response: button, checkboxChecked: false };
  },
});
const globalShortcut = {
  register: (key, run) => {
    shortcuts.set(key, run);
    return true;
  },
  isRegistered: (key) => shortcuts.has(key),
  unregister: (key) => shortcuts.delete(key),
  unregisterAll: () => shortcuts.clear(),
};
let copied = '';
const clipboard = inert('clipboard', {
  writeText: (text) => {
    copied = text;
  },
  readText: () => copied,
});

for (const name of ['relaunch', 'focus', 'setLoginItemSettings', 'setAsDefaultProtocolClient'])
  app[name] = (...args) => refuse(`app.${name}`, ...args);

// ---------- other programs and the network ----------

/** As if the program started and then did nothing: a test brings up its own Jarvis. */
function noProgram(file, ...rest) {
  refuse('program', file, ...rest.filter(Array.isArray).flat());
  const child = Object.assign(new EventEmitter(), { unref() {}, ref() {}, kill: () => false });
  setImmediate(() => {
    child.emit('spawn');
    rest.findLast((r) => typeof r === 'function')?.(new Error('not started: hidden'), '', '');
  });
  return child;
}
for (const name of ['spawn', 'exec', 'execFile', 'fork']) childProcess[name] = noProgram;
for (const name of ['spawnSync', 'execSync', 'execFileSync'])
  childProcess[name] = (file) => {
    refuse('program', file);
    throw new Error('a hidden Koi starts no other programs');
  };

const mayReach = (address) => {
  const { host } = new URL(address);
  if (allow.includes(host)) return true;
  refuse('network', address);
  return false;
};
const realFetch = globalThis.fetch;
globalThis.fetch = async (to, init) => {
  if (!mayReach(typeof to === 'string' || to instanceof URL ? to : to.url))
    throw new TypeError('fetch failed: a hidden Koi only reaches its own Jarvis');
  return realFetch(to, init);
};
const RealSocket = globalThis.WebSocket;
globalThis.WebSocket = class extends RealSocket {
  constructor(to, protocols) {
    // Port 9 answers nothing, so her code sees a connection that fails.
    super(mayReach(to) ? to : 'ws://127.0.0.1:9', protocols);
  }
};

// Pictures and anything else her pages load.
void real.app
  .whenReady()
  .then(() =>
    real.session.defaultSession.webRequest.onBeforeRequest(
      { urls: ['http://*/*', 'https://*/*', 'ws://*/*', 'wss://*/*'] },
      ({ url }, answer) => answer({ cancel: !mayReach(url) }),
    ),
  );

// ---------- what her code gets for `require('electron')` ----------

const instead = {
  BrowserWindow: HiddenWindow,
  Tray: HiddenTray,
  Notification: HiddenNotification,
  screen,
  globalShortcut,
  clipboard,
  shell: inert('shell'),
  dialog,
};
const electron = new Proxy({}, { get: (_t, key) => instead[key] ?? real[key] });
const load = Module._load;
Module._load = function (request, ...rest) {
  return request === 'electron' ? electron : load.call(this, request, ...rest);
};

// ---------- for the test (hidden.cjs calls these) ----------

const nameOf = (w) => {
  const url = w.webContents.getURL();
  return url ? new URL(url).hash.slice(1) || 'koi' : 'loading';
};
/** Front to back, as Windows would stack them: a window stays above the one it belongs to. */
const stacked = () =>
  [...states].sort(([a, s], [b, t]) => {
    if (s.parent === b) return -1;
    if (t.parent === a) return 1;
    return t.raised - s.raised;
  });
const find = (name) => [...states.keys()].find((w) => nameOf(w) === name);
const labels = (menu) =>
  menu.items
    .filter((i) => i.visible && i.type !== 'separator')
    .map((i) => ({
      label: i.label,
      ...(i.checked && { checked: true }),
      ...(!i.enabled && { enabled: false }),
      ...(i.submenu && { items: labels(i.submenu) }),
    }));
const menuNamed = (which) => {
  const menu = which === 'tray' ? trayMenu : popup;
  if (!menu) throw new Error(`There is no ${which} menu.`);
  return menu;
};

globalThis.hiddenKoi = {
  refused: () => refused,
  rescaleAll: () => {
    for (const [w, s] of states) rescale(w, s);
  },
  windows: () =>
    stacked().map(([w, s]) => ({
      name: nameOf(w),
      ...s.bounds,
      visible: s.visible,
      focused: focused === w,
      onTop: s.onTop,
      clickThrough: s.clickThrough,
      monitor: matching(s.bounds).label,
    })),
  monitors: () => displays,
  setMonitors: (next) => {
    const before = displays;
    displays = next.map(asDisplay);
    for (const [w, s] of states) rescale(w, s);
    for (const d of before)
      if (!displays.some((n) => n.id === d.id)) screen.emit('display-removed', {}, d);
    for (const d of displays) {
      const old = before.find((b) => b.id === d.id);
      if (!old) screen.emit('display-added', {}, d);
      else if (JSON.stringify(old) !== JSON.stringify(d))
        screen.emit('display-metrics-changed', {}, d, ['bounds', 'workArea', 'scaleFactor']);
    }
  },
  setCursor: (x, y) => {
    cursor = { x, y };
  },
  focus: (name) => setFocus(name ? find(name) : null),
  /** As Windows reports a window that the user dragged by its title bar, or sent elsewhere. */
  moveByHand: (name, x, y) => {
    const w = find(name);
    w.setBounds({ x, y });
    w.emit('moved', {});
  },
  /** The window's page in PNG, clear where it is clear, at its monitor's scaling. */
  picture: async (name) => {
    const w = find(name);
    rescale(w, states.get(w));
    const clear = { color: { r: 0, g: 0, b: 0, a: 0 } };
    await command(w, 'Emulation.setDefaultBackgroundColorOverride', clear);
    const { data } = await command(w, 'Page.captureScreenshot', { format: 'png' });
    return data;
  },
  answerWith: (index) => {
    button = index;
  },
  menu: (which) => labels(menuNamed(which)),
  pick: (which, path) => {
    let menu = menuNamed(which);
    let item;
    for (const label of path) {
      item = menu?.items.find((i) => i.label === label && i.visible);
      if (!item) throw new Error(`No "${label}" in ${JSON.stringify(menu && labels(menu))}`);
      menu = item.submenu;
    }
    if (!item.enabled) throw new Error(`"${item.label}" is greyed out.`);
    item.click();
    if (which !== 'tray') popup = null;
  },
  shortcut: (key) => {
    const run = key ? shortcuts.get(key) : [...shortcuts.values()][0];
    if (!run) throw new Error(`She did not register ${key ?? 'a shortcut'}.`);
    run();
  },
};

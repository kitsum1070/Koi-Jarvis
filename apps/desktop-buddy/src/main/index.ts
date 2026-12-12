import {
  app,
  BrowserWindow,
  globalShortcut,
  ipcMain,
  Menu,
  nativeImage,
  powerMonitor,
  screen,
  shell,
  Tray,
  type MenuItemConstructorOptions,
} from 'electron';
import { spawn } from 'node:child_process';
import { join } from 'node:path';
import {
  anchorFrom,
  buddyHeight,
  clampAnchor,
  clampInto,
  cornerAnchor,
  faceSize,
  placement,
  sameBox,
  SETTINGS_PANEL,
  settingsBounds,
  usableAnchor,
  type Box,
  type Placement,
  type Point,
} from '@shared/placement';
import {
  applyLyricsMessage,
  initialLyricsView,
  lyricsStatusText,
  offsetReply,
  SONG_ONLY,
  songName,
  withConnection,
} from '@shared/lyrics';
import { cleanLook, isSongLink, placedOnScreen, screenBounds } from '@shared/lyricsLook';
import { SAMPLE_MS, sampleLyricsView } from '@shared/lyricsSample';
import {
  clampSpriteScale,
  DEFAULT_SPRITE_SCALE,
  SIZE_PRESETS,
  stepScale,
  type BuddyMood,
  type LyricsPreviewState,
  type LyricsSettings,
  type LyricsView,
  type ProviderId,
  type ReplyEvent,
  type SecretName,
  type Settings,
  type SongDetails,
} from '@shared/types';
import { Agent } from './agent';
import { JarvisClient, JarvisError, JarvisOfflineError, type LyricsWatch } from './jarvis/client';
import { isLocalAddress, startJarvis } from './jarvis/launch';
import { createProvider } from './providers';
import type { Provider } from './providers/types';
import { SettingsStore } from './settings';

let win: BrowserWindow | null = null;
/** The settings window; see openSettings. */
let settingsWin: BrowserWindow | null = null;
/** Lyrics placed on the screen rather than beside her (see syncLyricsWindow). */
let lyricsWin: BrowserWindow | null = null;
/** Settings are open, or opening while the panel is drawn. */
let settingsOpen = false;
let tray: Tray | null = null;
/** The point under her feet; see placement.ts. Set when the first window opens. */
let anchor: Point = { x: 0, y: 0 };
/** Her feet inside the buddy column, as last given to the page. */
let feet: Point | null = null;
/** Hidden on purpose (tray or menu), so the watchdog leaves her hidden. */
let hiddenByUser = false;
/** The global shortcut that brings her back, as registered (empty if none could be). */
let summonKey = '';

// A separate profile folder, used by scripts/drive.cjs so test runs leave real settings alone.
const userDataOverride = process.env['BUDDY_USER_DATA'];
if (userDataOverride) app.setPath('userData', userDataOverride);

const store = new SettingsStore();
const jarvis = new JarvisClient({
  baseUrl: () => store.get().jarvisUrl,
  apiKey: () => store.getSecret('jarvis') ?? '',
});

let provider: Provider | null = null;
let providerKey = '';

/** Builds the provider lazily and only rebuilds when the relevant settings change. */
function currentProvider(): Provider {
  const s = store.get();
  const key = `${s.provider}|${s.models[s.provider]}|${s.ollamaUrl}`;
  if (!provider || providerKey !== key) {
    provider = createProvider(s.provider, s, (name) => store.getSecret(name), jarvis);
    providerKey = key;
  }
  return provider;
}

const agent = new Agent(currentProvider, { jarvis });

function sendMood(mood: BuddyMood): void {
  win?.webContents.send('buddy:mood', mood);
}

/** Warm-ups closer together than this are skipped; Jarvis keeps the model loaded far longer. */
const WARM_GAP_MS = 60_000;
let lastWarm = 0;
let warming = false;

/**
 * Asks Jarvis to load its reply model before a message needs it, since loading
 * takes 15 seconds or more. Runs when she starts, when Jarvis comes up, after
 * the PC wakes and when the pointer rests on her or her message box.
 */
async function warmJarvis(): Promise<void> {
  const s = store.get();
  if (s.provider !== 'jarvis' || warming || Date.now() - lastWarm < WARM_GAP_MS) return;
  warming = true;
  try {
    if ((await jarvis.isRunning()) && (await jarvis.warm(s.models.jarvis.trim()))) {
      lastWarm = Date.now();
    }
  } finally {
    warming = false;
  }
}

const scale = (): number => store.get().spriteScale;
const workAreas = (): Box[] => screen.getAllDisplays().map((d) => d.workArea);

/** Her face as drawn on a display; see faceSize. */
function faceOn(display: Electron.Display): number {
  return faceSize(scale(), display.scaleFactor);
}

/** The window's height where she stands now; see buddyHeight. */
function tall(): number {
  return buddyHeight(anchor, screen.getDisplayNearestPoint(anchor).workArea, scale());
}

// ---------- placement ----------

/**
 * Moving onto a monitor with a different scale factor makes Windows rescale the
 * window, which stretches the layout. Setting the full bounds, and setting them
 * again if the size came back wrong, keeps the window at its intended size.
 */
let placing = false;
function placeWindow(bounds: Box): void {
  if (!win || sameBox(win.getBounds(), bounds)) return;
  placing = true;
  try {
    win.setBounds(bounds);
    const [w, h] = win.getSize();
    if (w !== bounds.width || h !== bounds.height) win.setBounds(bounds);
  } finally {
    placing = false;
  }
}

/** Tells the page where her feet are in the window, so it can arrange her around them. */
function sendFeet(next: Point): void {
  if (feet && feet.x === next.x && feet.y === next.y) return;
  feet = next;
  win?.webContents.send('buddy:placement', next);
}

function place(p: Placement): void {
  sendFeet(p.feet);
  placeWindow(p.bounds);
}

/**
 * Keeps her whole face on the display nearest her feet, and puts the window
 * around her, wholly inside that display's work area.
 */
function placementNow(): Placement {
  const display = screen.getDisplayNearestPoint(anchor);
  anchor = clampAnchor(anchor, display.workArea, faceOn(display));
  return placement(anchor, scale(), tall(), display.workArea, faceOn(display));
}

function layout(): void {
  if (win) place(placementNow());
  syncLyricsWindow();
}

/** Pulls her back onto a display when the one she was on went away or changed. */
function keepOnScreen(): void {
  if (!win || dragging()) return;
  layout();
}

/** After a display change: settings back wholly onto a display if they were open. */
function displaysChanged(): void {
  keepOnScreen();
  if (settingsOpen) keepSettingsOnScreen();
}

/** Remembers where she was put, so she comes back there next time. */
function savePosition(): void {
  store.update({ position: anchor });
}

function moveToCorner(): void {
  const display = screen.getDisplayNearestPoint(screen.getCursorScreenPoint());
  anchor = cornerAnchor(display.workArea, faceOn(display));
  layout();
  savePosition();
  summon(false);
}

// ---------- staying in view ----------

/**
 * The 'screen-saver' level keeps her in the topmost band on Windows. The default
 * ('floating') keeps a window just below the taskbar, where the taskbar and other
 * always-on-top windows can end up covering her.
 */
function pinOnTop(): void {
  win?.setAlwaysOnTop(true, 'screen-saver');
}

/** Brings her back wherever she went: unhidden, on screen, on top, with the message box focused. */
function summon(focusInput = true): void {
  if (!win) {
    createWindow();
    return;
  }
  hiddenByUser = false;
  startLyrics();
  syncLyricsWindow();
  if (win.isMinimized()) win.restore();
  keepOnScreen();
  pinOnTop();
  win.show();
  win.moveTop();
  if (focusInput) {
    win.focus();
    win.webContents.send('buddy:focus-input');
  }
}

function hideBuddy(): void {
  hiddenByUser = true;
  closeSettings(false);
  win?.hide();
  syncLyricsWindow();
  // Hidden, she shows no lyrics, so Jarvis can stop watching the music.
  stopLyrics();
}

/** Every few seconds: undo anything that took her out of view without being asked to. */
function watchdog(): void {
  if (!win || hiddenByUser || dragging() || !shown) return;
  if (win.isMinimized()) win.restore();
  if (!win.isVisible()) win.showInactive();
  if (!win.isAlwaysOnTop()) pinOnTop();
  if (lyricsWin && !lyricsWin.isAlwaysOnTop()) lyricsWin.setAlwaysOnTop(true, 'screen-saver');
  keepOnScreen();
}

// ---------- dragging ----------

// Dragging is done here rather than with a CSS drag region: on Windows a drag
// region swallows mouse events, so hovering the face would show nothing.
let drag: { cursor: Point; from: Point; tall: number; at: number } | null = null;
/** A drag whose end never arrived stops counting after this long without a move. */
const DRAG_STALE_MS = 2000;

function dragging(): boolean {
  return drag !== null && Date.now() - drag.at < DRAG_STALE_MS;
}

function dragWindow(phase: 'start' | 'move' | 'end'): void {
  if (!win) return;
  if (phase === 'end') {
    if (!drag) return;
    const moved = anchor.x !== drag.from.x || anchor.y !== drag.from.y;
    drag = null;
    if (!moved) return;
    // Laying out again fits the window's height to the room above her feet where
    // she was put down, and undoes any late rescale from a monitor change.
    layout();
    savePosition();
    return;
  }
  const cursor = screen.getCursorScreenPoint();
  if (phase === 'start' || !drag) {
    drag = { cursor, from: anchor, tall: tall(), at: Date.now() };
    return;
  }
  drag.at = Date.now();
  // Her face follows the pointer, onto another monitor too, but stops at the edges
  // of the display under the cursor. The window keeps its height while she moves,
  // and near an edge it stops while her face carries on inside it.
  const display = screen.getDisplayNearestPoint(cursor);
  const area = display.workArea;
  anchor = clampAnchor(
    { x: drag.from.x + cursor.x - drag.cursor.x, y: drag.from.y + cursor.y - drag.cursor.y },
    area,
    faceOn(display),
  );
  place(placement(anchor, scale(), Math.min(drag.tall, area.height), area, faceOn(display)));
}

// ---------- size ----------

/** To her page and the settings page alike. */
function sendAll(channel: string, payload: unknown): void {
  win?.webContents.send(channel, payload);
  settingsWin?.webContents.send(channel, payload);
  lyricsWin?.webContents.send(channel, payload);
}

function broadcastSettings(): void {
  sendAll('settings:changed', store.get());
}

function setScale(next: number): void {
  const s = clampSpriteScale(next);
  if (s === scale()) return;
  store.update({ spriteScale: s });
  layout();
  broadcastSettings();
}

/** Screen pixels per CSS pixel where she is now (1.25 on a display scaled to 125%). */
function pixelRatio(): number {
  return win ? screen.getDisplayMatching(win.getBounds()).scaleFactor : 1;
}

function nudgeScale(steps: number): void {
  setScale(stepScale(scale(), steps, pixelRatio()));
}

function sizeMenu(): MenuItemConstructorOptions[] {
  const now = scale();
  return [
    ...SIZE_PRESETS.map((p): MenuItemConstructorOptions => ({
      label: p.label,
      type: 'radio',
      checked: Math.abs(now - p.scale) < 0.01,
      click: () => setScale(p.scale),
    })),
    { type: 'separator' },
    {
      label: 'Bigger',
      accelerator: 'Ctrl+=',
      registerAccelerator: false,
      click: () => nudgeScale(1),
    },
    {
      label: 'Smaller',
      accelerator: 'Ctrl+-',
      registerAccelerator: false,
      click: () => nudgeScale(-1),
    },
    {
      label: 'Reset size',
      accelerator: 'Ctrl+0',
      registerAccelerator: false,
      click: () => setScale(DEFAULT_SPRITE_SCALE),
    },
  ];
}

// ---------- the window ----------

let shown = false;

function loadPage(w: BrowserWindow, hash = ''): void {
  if (process.env['ELECTRON_RENDERER_URL']) {
    void w.loadURL(process.env['ELECTRON_RENDERER_URL'] + (hash ? `#${hash}` : ''));
  } else {
    void w.loadFile(join(__dirname, '../renderer/index.html'), hash ? { hash } : {});
  }
}

function createWindow(): void {
  const s = store.get();
  const primary = screen.getPrimaryDisplay();
  anchor =
    usableAnchor(s.position, workAreas()) ??
    cornerAnchor(primary.workArea, faceSize(s.spriteScale, primary.scaleFactor));
  // The new page asks for her feet once it loads (window:placement).
  const first = placementNow();
  feet = first.feet;
  const w = new BrowserWindow({
    ...first.bounds,
    transparent: true,
    backgroundColor: '#00000000',
    frame: false,
    alwaysOnTop: true,
    skipTaskbar: true,
    resizable: false,
    // Win+M, Win+Down and "minimise all" would hide her with no taskbar button to bring her back.
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    hasShadow: false,
    show: false,
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      sandbox: false,
      // The lyrics strip wakes once per line; Chromium's throttling of a window it thinks is
      // covered would show lines late. Nothing here polls, so this costs nothing.
      backgroundThrottling: false,
    },
  });
  win = w;
  w.setMenu(null);
  pinOnTop();
  w.once('ready-to-show', () => {
    shown = true;
    // Windows can create the window a few pixels off its intended size on scaled displays.
    // Laying out also opens the lyrics window, when lyrics go on the screen.
    layout();
    if (!hiddenByUser) w.show();
  });
  w.on('closed', () => {
    if (win === w) win = null;
  });
  w.on('minimize', () => {
    if (!hiddenByUser) w.restore();
  });
  // Another always-on-top window can take the top spot; take it back when she loses focus.
  // Open settings close when the click went somewhere other than her or them.
  w.on('blur', () => {
    pinOnTop();
    settingsMayClose();
  });
  w.on('always-on-top-changed', (_e, onTop) => {
    if (!onTop) pinOnTop();
  });
  // Windows can move the window itself (Win+Shift+arrow onto another display); keep her
  // anchor in step, then pull the window back inside the screen if it went past an edge.
  w.on('moved', () => {
    if (placing || dragging() || !win || !feet) return;
    anchor = anchorFrom(win.getBounds(), feet);
    layout();
    savePosition();
  });
  // A crashed page would leave an empty, invisible window behind.
  w.webContents.on('render-process-gone', (_e, details) => {
    if (details.reason !== 'clean-exit') w.webContents.reload();
  });

  loadPage(w);
}

/**
 * A transparent window can stay blank after the GPU process restarts, so she
 * gets a fresh window in the same place. The new one opens before the old one
 * closes, or the app would quit for want of windows.
 */
function recreateWindow(): void {
  const old = win;
  shown = false;
  createWindow();
  // Settings belong to the old window and close with it.
  old?.destroy();
  // The lyrics window may have gone blank too.
  lyricsWin?.destroy();
  lyricsWin = null;
  syncLyricsWindow();
}

// ---------- the lyrics window ----------

/** The screen lyrics go on: hers, or the main one if the user chose that. */
function lyricsArea(): Box {
  const display =
    store.get().lyricsLook.screen === 'main'
      ? screen.getPrimaryDisplay()
      : screen.getDisplayNearestPoint(anchor);
  return display.workArea;
}

/**
 * Lyrics placed on the screen (the island at the top, captions at the bottom) get a
 * clear window of their own there, which lets clicks through except on the song's
 * picture and card. Lyrics beside her are drawn in her own window, so this one goes.
 */
function syncLyricsWindow(): void {
  const look = store.get().lyricsLook;
  const bounds =
    win && shown && !hiddenByUser && placedOnScreen(look) ? screenBounds(look, lyricsArea()) : null;
  if (!bounds) {
    const old = lyricsWin;
    lyricsWin = null;
    old?.destroy();
    return;
  }
  if (!lyricsWin) {
    createLyricsWindow(bounds);
  } else if (!sameBox(lyricsWin.getBounds(), bounds)) {
    lyricsWin.setBounds(bounds);
  }
}

function createLyricsWindow(bounds: Box): void {
  const w = new BrowserWindow({
    ...bounds,
    transparent: true,
    backgroundColor: '#00000000',
    frame: false,
    alwaysOnTop: true,
    skipTaskbar: true,
    resizable: false,
    movable: false,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    hasShadow: false,
    // Never takes the keyboard from the app being used; clicks on its card still arrive.
    focusable: false,
    show: false,
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      sandbox: false,
      backgroundThrottling: false,
    },
  });
  lyricsWin = w;
  w.setMenu(null);
  w.setIgnoreMouseEvents(true, { forward: true });
  w.setAlwaysOnTop(true, 'screen-saver');
  w.once('ready-to-show', () => {
    if (lyricsWin === w) w.showInactive();
  });
  w.on('closed', () => {
    if (lyricsWin === w) lyricsWin = null;
  });
  w.webContents.on('render-process-gone', (_e, details) => {
    if (details.reason !== 'clean-exit') w.webContents.reload();
  });
  loadPage(w, 'lyrics');
}

// ---------- the settings window ----------

/**
 * Settings open in a window of their own, so its title bar can put them
 * anywhere on any display, apart from her, and they open there next time. The
 * window belongs to hers, which keeps it above her where the two overlap. It
 * is made on first use and only hidden on closing, so it opens at once after
 * that; the page drops the panel while hidden and draws it afresh each time.
 */
function createSettingsWindow(owner: BrowserWindow): BrowserWindow {
  const w = new BrowserWindow({
    ...SETTINGS_PANEL,
    parent: owner,
    transparent: true,
    backgroundColor: '#00000000',
    frame: false,
    alwaysOnTop: true,
    skipTaskbar: true,
    resizable: false,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    hasShadow: false,
    show: false,
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      sandbox: false,
    },
  });
  w.setMenu(null);
  w.setAlwaysOnTop(true, 'screen-saver');
  w.on('blur', settingsMayClose);
  // Put down after a drag by its title bar: kept wholly on that display, and remembered.
  w.on('moved', () => {
    if (placingSettings || settingsWin !== w) return;
    const kept = keepSettingsOnScreen();
    if (kept) store.update({ settingsPosition: { x: kept.x, y: kept.y } });
  });
  // Closed outright (Alt+F4, or with her window): the next open makes a new one.
  w.on('closed', () => {
    if (settingsWin !== w) return;
    settingsWin = null;
    if (!settingsOpen) return;
    settingsOpen = false;
    win?.webContents.send('settings-window:changed', { open: false, refocus: false });
  });
  w.webContents.on('render-process-gone', (_e, details) => {
    if (details.reason !== 'clean-exit') w.webContents.reload();
  });
  loadPage(w, 'settings');
  return w;
}

/** Like placeWindow: sets the bounds again if a monitor's scaling changed the size. */
let placingSettings = false;
function placeSettings(bounds: Box): void {
  const w = settingsWin;
  if (!w || sameBox(w.getBounds(), bounds)) return;
  placingSettings = true;
  try {
    w.setBounds(bounds);
    const [width, height] = w.getSize();
    if (width !== bounds.width || height !== bounds.height) w.setBounds(bounds);
  } finally {
    placingSettings = false;
  }
}

/** Pulls the settings window wholly onto the display it is mostly on. */
function keepSettingsOnScreen(): Box | null {
  if (!settingsWin) return null;
  const now = settingsWin.getBounds();
  const area = screen.getDisplayMatching(now).workArea;
  const kept = clampInto(
    {
      x: now.x,
      y: now.y,
      width: Math.min(SETTINGS_PANEL.width, area.width),
      height: Math.min(SETTINGS_PANEL.height, area.height),
    },
    area,
  );
  placeSettings(kept);
  return kept;
}

/** Opens settings where they were last put, or beside her the first time; see settingsBounds. */
function openSettings(): void {
  if (!win) return;
  settingsWin ??= createSettingsWindow(win);
  if (settingsOpen) {
    settingsWin.focus();
    return;
  }
  const display = screen.getDisplayNearestPoint(anchor);
  placeSettings(
    settingsBounds(
      store.get().settingsPosition,
      anchor,
      faceOn(display),
      workAreas(),
      display.workArea,
    ),
  );
  settingsOpen = true;
  // A page still loading asks for this itself (settings-window:is-open).
  settingsWin.webContents.send('settings-window:open', true);
}

/** The page has drawn the panel: show it, on top and with the keyboard. */
function showSettings(): void {
  const w = settingsWin;
  if (!w || !settingsOpen) return;
  if (!w.isVisible()) {
    w.setAlwaysOnTop(true, 'screen-saver');
    w.show();
    w.moveTop();
  }
  w.focus();
  win?.webContents.send('settings-window:changed', { open: true, refocus: false });
}

/** `refocus` gives the keyboard back to her (Esc, Done); after a click elsewhere it stays there. */
function closeSettings(refocus: boolean): void {
  if (!settingsOpen) return;
  settingsOpen = false;
  settingsWin?.hide();
  settingsWin?.webContents.send('settings-window:open', false);
  if (refocus && win?.isVisible()) win.focus();
  win?.webContents.send('settings-window:changed', { open: false, refocus });
}

function toggleSettings(): void {
  if (settingsOpen) closeSettings(true);
  else openSettings();
}

/**
 * Settings close on a click anywhere but her or them, like a menu. The page
 * decides, since it stays open while a key is being pasted from another window.
 * The window that takes the focus is only known a moment after the blur.
 */
function settingsMayClose(): void {
  setTimeout(() => {
    if (!settingsOpen || !settingsWin) return;
    const focused = BrowserWindow.getFocusedWindow();
    if (focused && (focused === settingsWin || focused === win)) return;
    settingsWin.webContents.send('window:blurred');
  }, 100);
}

// ---------- the shortcut that brings her back ----------

/** Tried in order; Win+Alt+J is rarely taken, Ctrl+Alt+J is the fallback. */
const SUMMON_KEYS = ['Super+Alt+J', 'Control+Alt+J'];

function shortcutLabel(key: string): string {
  return key.replace('Super', 'Win').replace('Control', 'Ctrl');
}

function registerSummonKey(): void {
  for (const key of SUMMON_KEYS) {
    try {
      if (globalShortcut.register(key, () => summon())) {
        summonKey = key;
        return;
      }
    } catch {
      // not available on this system; try the next one
    }
  }
}

// ---------- tray and menus ----------

/** Music now plays inside Jarvis; the tray asks Jarvis to stop it. */
async function stopMusic(): Promise<boolean> {
  try {
    return (await jarvis.stopMusic()).stopped;
  } catch {
    return false;
  }
}

// Set by a desktop launcher script that opens the buddy and the dashboard
// together. It takes one argument: "dashboard" or "stop".
const launcher = process.env['OPENJARVIS_LAUNCHER']?.trim() || '';

function runLauncher(mode: 'dashboard' | 'stop'): void {
  if (!launcher) return;
  const command = launcher.toLowerCase().endsWith('.vbs')
    ? { file: 'wscript.exe', args: [launcher, mode] }
    : { file: launcher, args: [mode] };
  spawn(command.file, command.args, { detached: true, stdio: 'ignore', windowsHide: true }).unref();
}

function showItem(): MenuItemConstructorOptions {
  return {
    label: summonKey ? `Show buddy (${shortcutLabel(summonKey)})` : 'Show buddy',
    click: () => summon(),
  };
}

// ---------- lyrics ----------

/** What the buddy knows about the playing song and its lyrics; see shared/lyrics.ts. */
let lyricsView: LyricsView = initialLyricsView();
let lyricsWatch: LyricsWatch | null = null;
let lyricsUrl = '';

/** A made-up song playing for a moment, so the look can be tried without music. */
let preview: { view: LyricsView; timer: ReturnType<typeof setTimeout> } | null = null;

/** What the lyrics show: the preview while it plays, else the song playing. */
function shownLyrics(): LyricsView {
  return preview?.view ?? lyricsView;
}

function setLyricsView(next: LyricsView): void {
  const before = lyricsView;
  if (next === before) return;
  lyricsView = next;
  // A song started while the sample shows: the user wants that song's lyrics.
  if (preview && next.track && next.track.key !== before.track?.key) stopPreview();
  if (!preview) sendAll('lyrics:view', next);
  sendPreviewState();
  if (before.show !== next.show || before.connection !== next.connection) refreshTray();
}

function previewLyrics(): void {
  if (preview) clearTimeout(preview.timer);
  const view = sampleLyricsView(Date.now());
  preview = { view, timer: setTimeout(() => stopPreview(), SAMPLE_MS) };
  sendAll('lyrics:view', view);
  sendPreviewState();
}

/** Ends the sample song early (or on time), and the real song's lyrics come back. */
function stopPreview(): void {
  if (!preview) return;
  clearTimeout(preview.timer);
  preview = null;
  sendAll('lyrics:view', lyricsView);
  sendPreviewState();
}

function previewState(): LyricsPreviewState {
  const v = lyricsView;
  const playing = v.connection === 'live' && v.track !== null && v.playback.status === 'playing';
  return { on: preview !== null, song: playing ? (v.track?.title ?? '') : '' };
}

let sentPreview = '';
function sendPreviewState(): void {
  const state = previewState();
  const key = JSON.stringify(state);
  if (key === sentPreview) return;
  sentPreview = key;
  sendAll('lyrics:previewing', state);
}

// The playing song's picture and details, fetched once each and kept for the song.
let coverFor: { id: string; data: Promise<string> } | null = null;
let detailsFor: { key: string; data: Promise<SongDetails | null> } | null = null;

function songCover(): Promise<string> {
  const id = lyricsView.track?.cover ?? '';
  if (!id || preview) return Promise.resolve('');
  if (coverFor?.id !== id) {
    const data = jarvis.lyricsCover().catch(() => '');
    coverFor = { id, data };
    // A failed fetch is tried again next time.
    void data.then((d) => {
      if (!d && coverFor?.data === data) coverFor = null;
    });
  }
  return coverFor.data;
}

function songDetails(): Promise<SongDetails | null> {
  const key = lyricsView.track?.key ?? '';
  if (!key || preview) return Promise.resolve(null);
  if (detailsFor?.key !== key) {
    const data = jarvis.lyricsDetails().catch(() => null);
    detailsFor = { key, data };
    void data.then((d) => {
      if (!d && detailsFor?.data === data) detailsFor = null;
    });
  }
  return detailsFor.data;
}

/** Watches Jarvis's lyrics stream while she is on screen (again after an address change). */
function startLyrics(): void {
  const url = store.get().jarvisUrl;
  if (lyricsWatch && lyricsUrl === url) return;
  stopLyrics();
  lyricsUrl = url;
  // Jarvis on another PC would read that PC's music, not this one's.
  if (!isLocalAddress(url)) {
    setLyricsView(withConnection(initialLyricsView(), 'remote'));
    return;
  }
  lyricsWatch = jarvis.watchLyrics(
    (message) => setLyricsView(applyLyricsMessage(lyricsView, message, Date.now())),
    (state) => setLyricsView(withConnection(lyricsView, state)),
    { client: `desktop-buddy ${app.getVersion()}` },
  );
}

function stopLyrics(): void {
  lyricsWatch?.stop();
  lyricsWatch = null;
  setLyricsView(withConnection(lyricsView, 'off'));
}

function lyricsError(e: unknown): string {
  if (e instanceof JarvisOfflineError) return 'Lyrics need Jarvis running.';
  if (e instanceof JarvisError && e.status === 404) return 'Update Jarvis to use lyrics.';
  return e instanceof Error ? e.message : String(e);
}

/** Runs a lyrics action from her menu and says how it went in her bubble. */
async function lyricsAction(work: () => Promise<string | null>): Promise<void> {
  try {
    const text = await work();
    if (text) sendNotice({ text });
  } catch (e) {
    sendNotice({ text: lyricsError(e), error: true });
  }
}

function setLyricsShown(show: boolean): void {
  void lyricsAction(async () => {
    await jarvis.lyricsDisplay(show);
    return null;
  });
}

const nudgeLyrics = (deltaMs: number) =>
  void lyricsAction(async () => offsetReply(await jarvis.lyricsOffset({ deltaMs })));

const resetLyrics = () =>
  void lyricsAction(async () => offsetReply(await jarvis.lyricsOffset({ reset: true })));

const wrongLyrics = () =>
  void lyricsAction(async () =>
    (await jarvis.lyricsWrong()) === 'synced'
      ? 'Trying other lyrics for this song.'
      : 'No other lyrics found, so they are hidden for this song.',
  );

const hideSongLyrics = (hidden: boolean) =>
  void lyricsAction(async () => {
    await jarvis.lyricsHideSong(hidden);
    return hidden ? 'Lyrics hidden for this song.' : 'Lyrics back on for this song.';
  });

/** The whole song's lyrics, in her bubble. */
const showFullLyrics = () =>
  void lyricsAction(async () => {
    const full = await jarvis.lyricsFull();
    const text = full.text.trim();
    if (!text) return 'No lyrics for this song.';
    const track = lyricsView.track;
    return track ? `${songName(track)}\n\n${text}` : text;
  });

/** Her Lyrics submenu: what the strip is doing, then the controls that apply now. */
function lyricsMenu(): MenuItemConstructorOptions[] {
  const v = lyricsView;
  const live = v.connection === 'live';
  const song = live && v.show && v.track !== null;
  const status = v.lyrics.status;
  const timed = song && (status === 'synced' || status === 'hidden');
  const found = timed || (song && (status === 'plain' || status === 'instrumental'));
  const lookupOff = song && status === 'lookup_off';
  return [
    ...(preview
      ? [{ label: 'Stop preview', click: () => stopPreview() }, { type: 'separator' as const }]
      : []),
    { label: lyricsStatusText(v), enabled: false },
    ...(lookupOff
      ? [
          {
            label: 'Turn on online lookup in Settings',
            click: () => openSettings(),
          },
        ]
      : []),
    { type: 'separator' },
    {
      label: 'Show lyrics',
      type: 'checkbox',
      checked: v.show,
      enabled: live,
      click: (item) => setLyricsShown(item.checked),
    },
    { label: 'Earlier by 0.5 s', enabled: timed, click: () => nudgeLyrics(500) },
    { label: 'Later by 0.5 s', enabled: timed, click: () => nudgeLyrics(-500) },
    {
      label: 'Reset timing',
      enabled: timed && v.lyrics.songOffsetMs !== 0,
      click: () => resetLyrics(),
    },
    { type: 'separator' },
    { label: 'Wrong lyrics', enabled: found, click: () => wrongLyrics() },
    v.lyrics.hidden
      ? { label: 'Show for this song', enabled: song, click: () => hideSongLyrics(false) }
      : { label: 'Hide for this song', enabled: timed, click: () => hideSongLyrics(true) },
    {
      label: 'Show full lyrics',
      enabled: timed || (song && v.lyrics.hasPlain),
      click: () => showFullLyrics(),
    },
    {
      // Also the way to the card when cover art is off and no picture shows.
      label: 'Song details',
      enabled: song && status !== 'hidden' && (status === 'synced' || SONG_ONLY.has(status)),
      click: () => sendAll('lyrics:card', true),
    },
  ];
}

function refreshTray(): void {
  tray?.setContextMenu(Menu.buildFromTemplate(trayMenu()));
}

function trayMenu(): MenuItemConstructorOptions[] {
  const dashboard: MenuItemConstructorOptions[] = launcher
    ? [{ label: 'Open dashboard', click: () => runLauncher('dashboard') }, { type: 'separator' }]
    : [];
  const quitAll: MenuItemConstructorOptions[] = launcher
    ? [
        {
          label: 'Quit Jarvis',
          click: () => {
            runLauncher('stop');
            app.quit();
          },
        },
      ]
    : [];
  return [
    ...dashboard,
    showItem(),
    { label: 'Hide', click: () => hideBuddy() },
    { label: 'Move to corner', click: () => moveToCorner() },
    { type: 'separator' },
    { label: 'Stop music', click: () => void stopMusic() },
    {
      label: 'Show lyrics',
      type: 'checkbox',
      checked: lyricsView.show,
      enabled: lyricsView.connection === 'live',
      click: (item) => setLyricsShown(item.checked),
    },
    { label: 'Forget conversation', click: () => agent.reset() },
    { type: 'separator' },
    { label: 'Close buddy', click: () => app.quit() },
    ...quitAll,
  ];
}

/** What a right-click on her face offers. */
function buddyMenu(): Menu {
  return Menu.buildFromTemplate([
    { label: 'Size', submenu: sizeMenu() },
    { label: 'Move to corner', click: () => moveToCorner() },
    { label: 'Lyrics', submenu: lyricsMenu() },
    { type: 'separator' },
    { label: 'Settings', click: () => openSettings() },
    {
      label: summonKey ? `Hide (${shortcutLabel(summonKey)} brings her back)` : 'Hide',
      click: () => hideBuddy(),
    },
    { type: 'separator' },
    { label: 'Close buddy', click: () => app.quit() },
  ]);
}

function createTray(): void {
  const icon = nativeImage.createFromPath(join(app.getAppPath(), 'assets/doggy/doggy_avatar.png'));
  tray = new Tray(icon.isEmpty() ? nativeImage.createEmpty() : icon);
  tray.setToolTip(
    summonKey ? `Desktop buddy (${shortcutLabel(summonKey)} shows her)` : 'Desktop buddy',
  );
  refreshTray();
  // Always brings her back; hiding is in the menu. A toggle here would hide a buddy
  // that was already lost off screen, and show her again in the same lost place.
  tray.on('click', () => summon());
}

function sendNotice(reply: ReplyEvent): void {
  win?.webContents.send('buddy:notice', reply);
}

// Set by the desktop launcher when it starts the Jarvis server together with
// the buddy, so she can appear before the server is ready.
const jarvisStarting = process.env['OPENJARVIS_STARTING'] === '1';
// The launcher itself gives the server four minutes.
const STARTUP_WAIT_MS = 4 * 60_000;
const STARTUP_POLL_MS = 500;

/** Resolves to whether Jarvis came up; null when the buddy is not waiting for it. */
let jarvisReady: Promise<boolean> | null = null;
let startupWatched = false;
/** Messages sent while waiting; they get the answer, so no separate "ready" bubble. */
let waitingMessages = 0;

async function pollJarvis(): Promise<boolean> {
  const deadline = Date.now() + STARTUP_WAIT_MS;
  while (Date.now() < deadline) {
    if (await jarvis.isRunning()) return true;
    await new Promise((r) => setTimeout(r, STARTUP_POLL_MS));
  }
  return false;
}

/** While the launcher starts Jarvis, say so and hold messages until it answers. */
function watchJarvisStartup(): void {
  jarvisReady = (async () => {
    if (await jarvis.isRunning()) return true;
    sendMood('thinking');
    sendNotice({
      text: "Jarvis is starting. I'll answer once it's ready.",
      sticky: true,
    });
    const ready = await pollJarvis();
    if (ready) void warmJarvis();
    if (waitingMessages === 0) {
      sendMood(ready ? 'happy' : 'sad');
      sendNotice(ready ? { text: JARVIS_READY } : offlineReply());
    }
    return ready;
  })().finally(() => {
    jarvisReady = null;
  });
}

const JARVIS_READY = 'Jarvis is ready.';

function offlineReply(): ReplyEvent {
  const local = isLocalAddress(store.get().jarvisUrl);
  return {
    text: local ? "Jarvis isn't running." : `I can't reach Jarvis at ${store.get().jarvisUrl}.`,
    error: true,
    action: local ? 'start-jarvis' : undefined,
  };
}

function registerIpc(): void {
  ipcMain.handle('buddy:send', async (_e, text: string): Promise<ReplyEvent> => {
    try {
      if (jarvisReady) {
        waitingMessages += 1;
        sendMood('thinking');
        try {
          await jarvisReady;
        } finally {
          waitingMessages -= 1;
        }
      }
      const reply = await agent.handle(text, sendMood);
      sendMood('happy');
      return { text: reply };
    } catch (e) {
      sendMood('sad');
      if (e instanceof JarvisOfflineError) return offlineReply();
      return { text: e instanceof Error ? e.message : String(e), error: true };
    }
  });

  ipcMain.handle('jarvis:start', async (): Promise<ReplyEvent> => {
    sendMood('working');
    try {
      await startJarvis(store.get().jarvisUrl, () => jarvis.isRunning());
      void warmJarvis();
      sendMood('happy');
      return { text: JARVIS_READY };
    } catch (e) {
      sendMood('sad');
      return { text: e instanceof Error ? e.message : String(e), error: true };
    }
  });
  ipcMain.handle('jarvis:status', () => jarvis.isRunning());
  ipcMain.on('jarvis:warm', () => void warmJarvis());

  ipcMain.handle('settings:get', () => store.get());
  ipcMain.handle('settings:update', (_e, patch: Partial<Settings>) => {
    if (patch.spriteScale !== undefined) patch.spriteScale = clampSpriteScale(patch.spriteScale);
    if (patch.lyricsLook !== undefined) patch.lyricsLook = cleanLook(patch.lyricsLook);
    const before = scale();
    const next = store.update(patch);
    if (next.spriteScale !== before) layout();
    if (patch.lyricsLook !== undefined) syncLyricsWindow();
    if (patch.jarvisUrl !== undefined && !hiddenByUser) startLyrics();
    broadcastSettings();
    return next;
  });
  ipcMain.handle('secrets:status', () => store.secretStatus());
  ipcMain.handle('secrets:set', (_e, name: SecretName, value: string) => {
    store.setSecret(name, value);
    provider = null;
    // A new Jarvis key may open the lyrics stream it refused.
    if (name === 'jarvis' && lyricsWatch) {
      stopLyrics();
      startLyrics();
    }
    return store.secretStatus();
  });

  ipcMain.handle('models:list', async (_e, id: ProviderId): Promise<string[]> => {
    const s = store.get();
    return createProvider(id, s, (name) => store.getSecret(name), jarvis).listModels();
  });

  ipcMain.handle('startpage:status', () => jarvis.startpageStatus());
  ipcMain.handle('startpage:sendCode', (_e, email: string) => jarvis.startpageSendCode(email));
  ipcMain.handle('startpage:verify', (_e, email: string, code: string) =>
    jarvis.startpageVerify(email, code),
  );
  ipcMain.handle('startpage:signOut', () => jarvis.startpageSignOut());

  ipcMain.handle('music:stop', () => stopMusic());
  ipcMain.handle('music:status', () => jarvis.musicStatus());
  ipcMain.handle('music:settings', (_e, patch: { volume?: number; defaultQuery?: string }) =>
    jarvis.musicSettings(patch),
  );

  // Translation goes through Jarvis whichever model answers her messages.
  const translating = async <T>(run: () => Promise<T>): Promise<T> => {
    try {
      return await run();
    } catch (e) {
      if (e instanceof JarvisOfflineError) throw new Error('Start Jarvis to translate.');
      if (e instanceof Error && /status 404/.test(e.message)) {
        throw new Error('Restart Jarvis to turn on translation.');
      }
      throw e;
    }
  };
  ipcMain.handle('translate:lookup', (_e, text: string) =>
    translating(() => jarvis.translateLookup(String(text), store.get().translateLanguage)),
  );
  ipcMain.handle('translate:text', (_e, text: string) =>
    translating(() => jarvis.translateText(String(text), store.get().translateLanguage)),
  );

  // A new page (first load, or recreated after a GPU crash) asks for the song so far, and
  // Jarvis is asked for a fresh snapshot in case the page's clock fell behind.
  ipcMain.handle('lyrics:get', () => {
    lyricsWatch?.resync();
    return shownLyrics();
  });
  ipcMain.handle('lyrics:cover', () => songCover());
  ipcMain.handle('lyrics:details', () => songDetails());
  ipcMain.on('lyrics:open', (_e, url: unknown) => {
    if (typeof url === 'string' && isSongLink(url)) void shell.openExternal(url);
  });
  ipcMain.on('lyrics:nudge', (_e, deltaMs: unknown) => {
    const ms = Math.sign(Number(deltaMs) || 0) * 500;
    if (ms && !preview) nudgeLyrics(ms);
  });
  ipcMain.on('lyrics:preview', (_e, on: unknown) =>
    on === false ? stopPreview() : previewLyrics(),
  );
  ipcMain.handle('lyrics:preview-state', () => previewState());
  const lyricsSetting = async <T>(run: () => Promise<T>): Promise<T> => {
    try {
      return await run();
    } catch (e) {
      if (e instanceof JarvisOfflineError)
        throw new Error('Start Jarvis to change lyrics settings.');
      throw new Error(lyricsError(e));
    }
  };
  ipcMain.handle('lyrics:settings', () => lyricsSetting(() => jarvis.lyricsSettings()));
  ipcMain.handle('lyrics:update-settings', (_e, patch: Partial<LyricsSettings>) => {
    const clean: Partial<LyricsSettings> = {};
    if (typeof patch?.show === 'boolean') clean.show = patch.show;
    if (typeof patch?.online === 'boolean') clean.online = patch.online;
    if (typeof patch?.hide_fullscreen === 'boolean') clean.hide_fullscreen = patch.hide_fullscreen;
    if (patch?.chinese && ['as_found', 'traditional', 'simplified'].includes(patch.chinese)) {
      clean.chinese = patch.chinese;
    }
    if (typeof patch?.global_offset_ms === 'number' && Number.isFinite(patch.global_offset_ms)) {
      clean.global_offset_ms = Math.max(-1000, Math.min(1000, Math.round(patch.global_offset_ms)));
    }
    return lyricsSetting(() => jarvis.updateLyricsSettings(clean));
  });
  ipcMain.handle('lyrics:clear', () => lyricsSetting(() => jarvis.clearLyrics()));

  // The renderer listens for notices by now, so the startup bubble cannot be missed.
  ipcMain.on('buddy:ready', () => {
    if (!jarvisStarting || startupWatched) return;
    startupWatched = true;
    watchJarvisStartup();
  });
  ipcMain.handle('buddy:shortcut', () => (summonKey ? shortcutLabel(summonKey) : ''));
  ipcMain.on('buddy:menu', () => buddyMenu().popup(win ? { window: win } : {}));
  ipcMain.on('size:nudge', (_e, steps: number) => nudgeScale(Math.sign(Number(steps) || 0)));
  ipcMain.on('settings-window:toggle', () => toggleSettings());
  ipcMain.on('settings-window:close', (_e, refocus: boolean) => closeSettings(Boolean(refocus)));
  ipcMain.on('settings-window:ready', () => showSettings());
  ipcMain.handle('settings-window:is-open', () => settingsOpen);
  ipcMain.handle('window:placement', () => feet ?? placementNow().feet);
  ipcMain.on('window:drag', (_e, phase: 'start' | 'move' | 'end') => dragWindow(phase));
  // Clicks on the empty, see-through part of the window go to whatever is behind her.
  ipcMain.on('window:passthrough', (e, ignore: boolean) =>
    BrowserWindow.fromWebContents(e.sender)?.setIgnoreMouseEvents(Boolean(ignore), {
      forward: true,
    }),
  );
  ipcMain.on('window:hide', () => hideBuddy());
  ipcMain.on('app:quit', () => app.quit());
}

const WATCHDOG_MS = 5000;

// Only one buddy at a time: a second launch quits and brings the first one forward.
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => summon());
  app.whenReady().then(() => {
    registerIpc();
    registerSummonKey();
    createWindow();
    createTray();
    screen.on('display-added', displaysChanged);
    screen.on('display-removed', displaysChanged);
    screen.on('display-metrics-changed', displaysChanged);
    // Displays settle a moment after waking or unlocking, so check again shortly after.
    const afterWake = () => {
      keepOnScreen();
      setTimeout(watchdog, 1500);
      void warmJarvis();
      // The player may have moved on while the PC slept; start again from where it is.
      lyricsWatch?.resync();
    };
    powerMonitor.on('resume', afterWake);
    powerMonitor.on('unlock-screen', afterWake);
    setInterval(watchdog, WATCHDOG_MS);
    // The line being sung shows under her while music plays.
    startLyrics();
    // Reminders set with Jarvis pop up in her bubble (Windows shows a notification too).
    jarvis.watchReminders((reminder) => {
      summon(false);
      sendMood('love');
      sendNotice({ text: `Reminder: ${reminder.text}`, sticky: true });
    });
    // Unless a launcher is still starting Jarvis; then the startup watch warms it.
    if (!jarvisStarting) void warmJarvis();
  });
  app.on('child-process-gone', (_e, details) => {
    if (details.type === 'GPU' && win) recreateWindow();
  });
}

// The windows only ever show their own page. A link (the song card's, even middle-clicked)
// opens in the browser when it is a music service's page, and nowhere otherwise.
app.on('web-contents-created', (_e, contents) => {
  contents.setWindowOpenHandler(({ url }) => {
    if (isSongLink(url)) void shell.openExternal(url);
    return { action: 'deny' };
  });
  contents.on('will-navigate', (e) => e.preventDefault());
});

app.on('will-quit', () => globalShortcut.unregisterAll());
app.on('window-all-closed', () => app.quit());

/**
 * Her own window: where it goes, dragging it, keeping it on screen and on top,
 * and bringing her back or hiding her.
 */
import { BrowserWindow, screen } from 'electron';
import {
  anchorFrom,
  buddyHeight,
  clampAnchor,
  cornerAnchor,
  faceSize,
  placement,
  sameBox,
  usableAnchor,
  type Box,
  type Placement,
  type Point,
} from '@shared/placement';
import { clampSpriteScale, stepScale } from '@shared/types';
import { store } from './context';
import { startLyrics, stopLyrics } from './lyrics';
import { destroyLyricsWindow, keepLyricsOnTop, syncLyricsWindow } from './lyricsWindow';
import {
  closeSettings,
  settingsBackOnScreen,
  settingsFollowHer,
  settingsMayClose,
} from './settingsWindow';
import {
  broadcastSettings,
  faceOn,
  loadPage,
  PRELOAD,
  reloadWhenCrashed,
  scale,
  screens,
  sendAll,
  ui,
  workAreas,
} from './ui';

/** Her feet inside the buddy column, as last given to the page. */
let feet: Point | null = null;

/** The window's height where she stands now; see buddyHeight. */
function tall(): number {
  return buddyHeight(ui.anchor, screen.getDisplayNearestPoint(ui.anchor).workArea, scale());
}

// ---------- placement ----------

/**
 * Moving onto a monitor with a different scale factor makes Windows rescale the
 * window, which stretches the layout. Setting the full bounds, and setting them
 * again if the size came back wrong, keeps the window at its intended size.
 */
let placing = false;
function placeWindow(bounds: Box): void {
  const win = ui.win;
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
  ui.win?.webContents.send('buddy:placement', next);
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
  const display = screen.getDisplayNearestPoint(ui.anchor);
  ui.anchor = clampAnchor(ui.anchor, display.workArea, faceOn(display));
  return placement(ui.anchor, scale(), tall(), display.workArea, faceOn(display));
}

/** Her feet in the window, for a page that has just loaded. */
export function feetNow(): Point {
  return feet ?? placementNow().feet;
}

export function layout(): void {
  if (ui.win) place(placementNow());
  settingsFollowHer();
  syncLyricsWindow();
}

/** Pulls her back onto a display when the one she was on went away or changed. */
export function keepOnScreen(): void {
  if (!ui.win || dragging()) return;
  layout();
}

/**
 * After a display change: her and, if open, settings back wholly onto a display. The
 * lyrics go back to the monitor chosen for them once it is there again.
 */
export function displaysChanged(): void {
  keepOnScreen();
  settingsBackOnScreen();
  sendAll('screens:changed', screens());
}

/** Remembers where she was put, so she comes back there next time. */
function savePosition(): void {
  store.update({ position: ui.anchor });
}

export function moveToCorner(): void {
  const display = screen.getDisplayNearestPoint(screen.getCursorScreenPoint());
  ui.anchor = cornerAnchor(display.workArea, faceOn(display));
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
  ui.win?.setAlwaysOnTop(true, 'screen-saver');
}

/**
 * Brings her back wherever she went: unhidden, on screen and on top. With `focusInput` she takes
 * the keyboard, ready to type; without it, it stays with the app being used.
 */
export function summon(focusInput = true): void {
  const win = ui.win;
  if (!win) {
    createWindow(focusInput);
    return;
  }
  ui.hiddenByUser = false;
  startLyrics();
  syncLyricsWindow();
  if (win.isMinimized()) win.restore();
  keepOnScreen();
  pinOnTop();
  // show() also makes hers the active window, even when she is on screen already.
  if (focusInput) win.show();
  else win.showInactive();
  win.moveTop();
  if (focusInput) {
    win.focus();
    win.webContents.send('buddy:focus-input');
  }
}

export function hideBuddy(): void {
  ui.hiddenByUser = true;
  closeSettings(false);
  ui.win?.hide();
  syncLyricsWindow();
  // Hidden, she shows no lyrics, so Jarvis can stop watching the music.
  stopLyrics();
}

/** Every few seconds: undo anything that took her out of view without being asked to. */
export function watchdog(): void {
  const win = ui.win;
  if (!win || ui.hiddenByUser || dragging() || !ui.shown) return;
  if (win.isMinimized()) win.restore();
  if (!win.isVisible()) win.showInactive();
  if (!win.isAlwaysOnTop()) pinOnTop();
  keepLyricsOnTop();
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

export function dragWindow(phase: 'start' | 'move' | 'end'): void {
  if (!ui.win) return;
  if (phase === 'end') {
    if (!drag) return;
    const moved = ui.anchor.x !== drag.from.x || ui.anchor.y !== drag.from.y;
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
    drag = { cursor, from: ui.anchor, tall: tall(), at: Date.now() };
    return;
  }
  drag.at = Date.now();
  // Her face follows the pointer, onto another monitor too, but stops at the edges
  // of the display under the cursor. The window keeps its height while she moves,
  // and near an edge it stops while her face carries on inside it.
  const display = screen.getDisplayNearestPoint(cursor);
  const area = display.workArea;
  ui.anchor = clampAnchor(
    { x: drag.from.x + cursor.x - drag.cursor.x, y: drag.from.y + cursor.y - drag.cursor.y },
    area,
    faceOn(display),
  );
  place(placement(ui.anchor, scale(), Math.min(drag.tall, area.height), area, faceOn(display)));
}

// ---------- size ----------

export function setScale(next: number): void {
  const s = clampSpriteScale(next);
  if (s === scale()) return;
  store.update({ spriteScale: s });
  layout();
  broadcastSettings();
}

/** Screen pixels per CSS pixel where she is now (1.25 on a display scaled to 125%). */
function pixelRatio(): number {
  return ui.win ? screen.getDisplayMatching(ui.win.getBounds()).scaleFactor : 1;
}

export function nudgeScale(steps: number): void {
  setScale(stepScale(scale(), steps, pixelRatio()));
}

// ---------- the window ----------

export function createWindow(takeKeyboard = true): void {
  const s = store.get();
  const primary = screen.getPrimaryDisplay();
  ui.anchor =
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
      ...PRELOAD,
      // The lyrics strip wakes once per line; Chromium's throttling of a window it thinks is
      // covered would show lines late. Nothing here polls, so this costs nothing.
      backgroundThrottling: false,
    },
  });
  ui.win = w;
  w.setMenu(null);
  pinOnTop();
  w.once('ready-to-show', () => {
    ui.shown = true;
    // Windows can create the window a few pixels off its intended size on scaled displays.
    // Laying out also opens the lyrics window, when lyrics go on the screen.
    layout();
    if (ui.hiddenByUser) return;
    if (takeKeyboard) w.show();
    else w.showInactive();
  });
  w.on('closed', () => {
    if (ui.win === w) ui.win = null;
  });
  w.on('minimize', () => {
    if (!ui.hiddenByUser) w.restore();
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
    if (placing || dragging() || !ui.win || !feet) return;
    ui.anchor = anchorFrom(ui.win.getBounds(), feet);
    layout();
    savePosition();
  });
  reloadWhenCrashed(w);

  loadPage(w);
}

/**
 * A transparent window can stay blank after the GPU process restarts, so she
 * gets a fresh window in the same place. The new one opens before the old one
 * closes, or the app would quit for want of windows.
 */
export function recreateWindow(): void {
  const old = ui.win;
  ui.shown = false;
  createWindow(old?.isFocused() ?? false);
  // Settings belong to the old window and close with it.
  old?.destroy();
  // The lyrics window may have gone blank too.
  destroyLyricsWindow();
  syncLyricsWindow();
}

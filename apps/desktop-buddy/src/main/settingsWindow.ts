/**
 * Settings open in a window of their own on her display, so its title bar can
 * put them anywhere, apart from her. They open there next time if she is on
 * that display, and beside her if not. The window belongs to hers, which keeps
 * it above her where the two overlap. It is made on first use and only hidden
 * on closing, so it opens at once after that; the page drops the panel while
 * hidden and draws it afresh each time.
 */
import { BrowserWindow, screen } from 'electron';
import { clampInto, sameBox, SETTINGS_PANEL, settingsBounds, type Box } from '@shared/placement';
import { store } from './context';
import { faceOn, loadPage, PRELOAD, reloadWhenCrashed, ui } from './ui';

/** Settings are open, or opening while the panel is drawn. */
let settingsOpen = false;

export function isSettingsOpen(): boolean {
  return settingsOpen;
}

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
    webPreferences: { ...PRELOAD },
  });
  w.setMenu(null);
  w.setAlwaysOnTop(true, 'screen-saver');
  w.on('blur', settingsMayClose);
  // Put down after a drag by its title bar: kept wholly on that display, and remembered.
  w.on('moved', () => {
    if (placingSettings || ui.settingsWin !== w) return;
    const kept = keepSettingsOnScreen();
    if (kept) store.update({ settingsPosition: { x: kept.x, y: kept.y } });
  });
  // Closed outright (Alt+F4, or with her window): the next open makes a new one.
  w.on('closed', () => {
    if (ui.settingsWin !== w) return;
    ui.settingsWin = null;
    if (!settingsOpen) return;
    settingsOpen = false;
    ui.win?.webContents.send('settings-window:changed', { open: false, refocus: false });
  });
  reloadWhenCrashed(w);
  loadPage(w, 'settings');
  return w;
}

/** Like placeWindow: sets the bounds again if a monitor's scaling changed the size. */
let placingSettings = false;
function placeSettings(bounds: Box): void {
  const w = ui.settingsWin;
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
  if (!ui.settingsWin) return null;
  const now = ui.settingsWin.getBounds();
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

/** After a display change: settings back wholly onto a display if they were open. */
export function settingsBackOnScreen(): void {
  if (settingsOpen) keepSettingsOnScreen();
}

/** The display she was on when settings were last placed. */
let placedOn: number | null = null;

/** Puts settings on her display; see settingsBounds. */
function placeOnHerDisplay(display: Electron.Display): void {
  placedOn = display.id;
  placeSettings(
    settingsBounds(store.get().settingsPosition, ui.anchor, faceOn(display), display.workArea),
  );
}

/**
 * Open settings come along when she goes to another display. While she stays on
 * one, they stay where they were dragged, on another display too.
 */
export function settingsFollowHer(): void {
  if (!settingsOpen) return;
  const display = screen.getDisplayNearestPoint(ui.anchor);
  if (display.id !== placedOn) placeOnHerDisplay(display);
}

/** Opens settings on her display. */
export function openSettings(): void {
  if (!ui.win) return;
  ui.settingsWin ??= createSettingsWindow(ui.win);
  if (settingsOpen) {
    ui.settingsWin.focus();
    return;
  }
  placeOnHerDisplay(screen.getDisplayNearestPoint(ui.anchor));
  settingsOpen = true;
  // A page still loading asks for this itself (settings-window:is-open).
  ui.settingsWin.webContents.send('settings-window:open', true);
}

/** The page has drawn the panel: show it, on top and with the keyboard. */
export function showSettings(): void {
  const w = ui.settingsWin;
  if (!w || !settingsOpen) return;
  if (!w.isVisible()) {
    w.setAlwaysOnTop(true, 'screen-saver');
    w.show();
    w.moveTop();
  }
  w.focus();
  ui.win?.webContents.send('settings-window:changed', { open: true, refocus: false });
}

/** `refocus` gives the keyboard back to her (Esc, Done); after a click elsewhere it stays there. */
export function closeSettings(refocus: boolean): void {
  if (!settingsOpen) return;
  settingsOpen = false;
  ui.settingsWin?.hide();
  ui.settingsWin?.webContents.send('settings-window:open', false);
  if (refocus && ui.win?.isVisible()) ui.win.focus();
  ui.win?.webContents.send('settings-window:changed', { open: false, refocus });
}

export function toggleSettings(): void {
  if (settingsOpen) closeSettings(true);
  else openSettings();
}

/**
 * Settings close on a click anywhere but her or them, like a menu. The page
 * decides, since it stays open while a key is being pasted from another window.
 * The window that takes the focus is only known a moment after the blur.
 */
export function settingsMayClose(): void {
  setTimeout(() => {
    if (!settingsOpen || !ui.settingsWin) return;
    const focused = BrowserWindow.getFocusedWindow();
    if (focused && (focused === ui.settingsWin || focused === ui.win)) return;
    ui.settingsWin.webContents.send('window:blurred');
  }, 100);
}

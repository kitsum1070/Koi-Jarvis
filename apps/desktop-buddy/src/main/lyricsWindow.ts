/**
 * Lyrics placed on the screen (the island at the top, captions at the bottom) get a
 * clear window of their own there, which lets clicks through except on the song's
 * picture and card. Lyrics beside her are drawn in her own window, so this one goes.
 */
import { BrowserWindow, screen } from 'electron';
import { sameBox, type Box } from '@shared/placement';
import { placedOnScreen, screenBounds } from '@shared/lyricsLook';
import { chosenScreen } from '@shared/screens';
import { store } from './context';
import { loadPage, PRELOAD, reloadWhenCrashed, screens, ui } from './ui';

/** The screen lyrics go on: the one the user chose while it is connected, or else hers. */
function lyricsArea(): Box {
  const chosen = chosenScreen(store.get().lyricsLook, screens());
  const display =
    (chosen && screen.getAllDisplays().find((d) => d.id === chosen.id)) ??
    screen.getDisplayNearestPoint(ui.anchor);
  return display.workArea;
}

export function syncLyricsWindow(): void {
  const look = store.get().lyricsLook;
  const bounds =
    ui.win && ui.shown && !ui.hiddenByUser && placedOnScreen(look)
      ? screenBounds(look, lyricsArea())
      : null;
  if (!bounds) {
    destroyLyricsWindow();
    return;
  }
  if (!ui.lyricsWin) {
    createLyricsWindow(bounds);
  } else if (!sameBox(ui.lyricsWin.getBounds(), bounds)) {
    ui.lyricsWin.setBounds(bounds);
    // Windows rescales a window that lands on a monitor with other scaling; set it once more.
    if (!sameBox(ui.lyricsWin.getBounds(), bounds)) ui.lyricsWin.setBounds(bounds);
  }
}

export function destroyLyricsWindow(): void {
  const old = ui.lyricsWin;
  ui.lyricsWin = null;
  old?.destroy();
}

export function keepLyricsOnTop(): void {
  const w = ui.lyricsWin;
  if (w && !w.isAlwaysOnTop()) w.setAlwaysOnTop(true, 'screen-saver');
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
    webPreferences: { ...PRELOAD, backgroundThrottling: false },
  });
  ui.lyricsWin = w;
  w.setMenu(null);
  w.setIgnoreMouseEvents(true, { forward: true });
  w.setAlwaysOnTop(true, 'screen-saver');
  w.once('ready-to-show', () => {
    if (ui.lyricsWin === w) w.showInactive();
  });
  w.on('closed', () => {
    if (ui.lyricsWin === w) ui.lyricsWin = null;
  });
  reloadWhenCrashed(w);
  loadPage(w, 'lyrics');
}

/**
 * The three windows and where she stands, shared by the modules that place
 * and draw them, plus the messages every page listens for.
 */
import { screen, type BrowserWindow } from 'electron';
import { join } from 'node:path';
import { faceSize, type Box, type Point } from '@shared/placement';
import { nameScreens, type ScreenInfo } from '@shared/screens';
import type { BuddyMood, ReplyEvent, WaitingReminder } from '@shared/types';
import { store } from './context';

export const ui = {
  win: null as BrowserWindow | null,
  /** The settings window; see settingsWindow.ts. */
  settingsWin: null as BrowserWindow | null,
  /** Lyrics placed on the screen rather than beside her; see lyricsWindow.ts. */
  lyricsWin: null as BrowserWindow | null,
  /** The point under her feet; see placement.ts. Set when the first window opens. */
  anchor: { x: 0, y: 0 } as Point,
  /** Hidden on purpose (tray or menu), so the watchdog leaves her hidden. */
  hiddenByUser: false,
  /** Her window has been shown once since it was made. */
  shown: false,
};

export const scale = (): number => store.get().spriteScale;
export const workAreas = (): Box[] => screen.getAllDisplays().map((d) => d.workArea);

/** The connected monitors, named for the settings. */
export const screens = (): ScreenInfo[] =>
  nameScreens(screen.getAllDisplays(), screen.getPrimaryDisplay().id);

/** Her face as drawn on a display; see faceSize. */
export function faceOn(display: Electron.Display): number {
  return faceSize(scale(), display.scaleFactor);
}

/** To her page, the settings page and the lyrics page alike. */
export function sendAll(channel: string, payload: unknown): void {
  ui.win?.webContents.send(channel, payload);
  ui.settingsWin?.webContents.send(channel, payload);
  ui.lyricsWin?.webContents.send(channel, payload);
}

export function broadcastSettings(): void {
  sendAll('settings:changed', store.get());
}

export function sendMood(mood: BuddyMood): void {
  ui.win?.webContents.send('buddy:mood', mood);
}

/** The reply so far while it is being written; empty takes it back. */
export function sendReplyText(text: string): void {
  ui.win?.webContents.send('buddy:reply-text', text);
}

export function sendNotice(reply: ReplyEvent): void {
  ui.win?.webContents.send('buddy:notice', reply);
}

export function sendReminders(waiting: WaitingReminder[]): void {
  ui.win?.webContents.send('buddy:reminders', waiting);
}

export function loadPage(w: BrowserWindow, hash = ''): void {
  if (process.env['ELECTRON_RENDERER_URL']) {
    void w.loadURL(process.env['ELECTRON_RENDERER_URL'] + (hash ? `#${hash}` : ''));
  } else {
    void w.loadFile(join(__dirname, '../renderer/index.html'), hash ? { hash } : {});
  }
}

/** A crashed page would leave an empty, invisible window behind. */
export function reloadWhenCrashed(w: BrowserWindow): void {
  w.webContents.on('render-process-gone', (_e, details) => {
    if (details.reason !== 'clean-exit') w.webContents.reload();
  });
}

/** Every window loads the same preload, sandboxed: it only needs contextBridge and ipcRenderer. */
export const PRELOAD = {
  preload: join(__dirname, '../preload/index.js'),
  sandbox: true,
} as const;

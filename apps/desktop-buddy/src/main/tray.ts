/** The tray icon, her right-click menu and the shortcut that brings her back. */
import {
  app,
  globalShortcut,
  Menu,
  nativeImage,
  Tray,
  type MenuItemConstructorOptions,
} from 'electron';
import { spawn } from 'node:child_process';
import { join } from 'node:path';
import { DEFAULT_SPRITE_SCALE, SIZE_PRESETS } from '@shared/types';
import { hideBuddy, moveToCorner, nudgeScale, setScale, summon } from './buddyWindow';
import { agent, stopMusic } from './context';
import { currentLyrics, lyricsMenu, setLyricsShown } from './lyrics';
import { openSettings } from './settingsWindow';
import { scale, ui } from './ui';

let tray: Tray | null = null;

// ---------- the shortcut that brings her back ----------

/** Tried in order; Win+Alt+J is rarely taken, Ctrl+Alt+J is the fallback. */
const SUMMON_KEYS = ['Super+Alt+J', 'Control+Alt+J'];

/** The global shortcut that brings her back, as registered (empty if none could be). */
let summonKey = '';

/** The shortcut as people write it ("Win+Alt+J"), or empty when none is registered. */
export function summonLabel(): string {
  return summonKey.replace('Super', 'Win').replace('Control', 'Ctrl');
}

export function registerSummonKey(): void {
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

// ---------- the launcher ----------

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

// ---------- menus ----------

function showItem(): MenuItemConstructorOptions {
  const key = summonLabel();
  return {
    label: key ? `Show buddy (${key})` : 'Show buddy',
    click: () => summon(),
  };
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

function trayMenu(): MenuItemConstructorOptions[] {
  const lyrics = currentLyrics();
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
      checked: lyrics.show,
      enabled: lyrics.connection === 'live',
      click: (item) => setLyricsShown(item.checked),
    },
    { label: 'Forget conversation', click: () => agent.reset() },
    { type: 'separator' },
    { label: 'Close buddy', click: () => app.quit() },
    ...quitAll,
  ];
}

export function refreshTray(): void {
  tray?.setContextMenu(Menu.buildFromTemplate(trayMenu()));
}

/** What a right-click on her face offers. */
export function popupBuddyMenu(): void {
  const key = summonLabel();
  Menu.buildFromTemplate([
    { label: 'Size', submenu: sizeMenu() },
    { label: 'Move to corner', click: () => moveToCorner() },
    { label: 'Lyrics', submenu: lyricsMenu() },
    { type: 'separator' },
    { label: 'Settings', click: () => openSettings() },
    {
      label: key ? `Hide (${key} brings her back)` : 'Hide',
      click: () => hideBuddy(),
    },
    { type: 'separator' },
    { label: 'Close buddy', click: () => app.quit() },
  ]).popup(ui.win ? { window: ui.win } : {});
}

export function createTray(): void {
  const icon = nativeImage.createFromPath(join(app.getAppPath(), 'assets/doggy/doggy_avatar.png'));
  tray = new Tray(icon.isEmpty() ? nativeImage.createEmpty() : icon);
  const key = summonLabel();
  tray.setToolTip(key ? `Desktop buddy (${key} shows her)` : 'Desktop buddy');
  refreshTray();
  // Always brings her back; hiding is in the menu. A toggle here would hide a buddy
  // that was already lost off screen, and show her again in the same lost place.
  tray.on('click', () => summon());
}

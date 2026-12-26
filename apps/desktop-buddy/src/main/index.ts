/** Starts the buddy: one instance, her window, the tray, and what keeps them in step. */
import { app, globalShortcut, powerMonitor, screen, shell } from 'electron';
import { isSongLink } from '@shared/lyricsLook';
import {
  createWindow,
  displaysChanged,
  keepOnScreen,
  recreateWindow,
  summon,
  watchdog,
} from './buddyWindow';
import { jarvis, warmJarvis } from './context';
import { registerIpc } from './ipc';
import { resyncLyrics, startLyrics, whenShowChanges } from './lyrics';
import { handOverReminders, showReminder, snoozedElsewhere, takeOverReminders } from './reminders';
import { jarvisStarting, replacesKoi } from './startup';
import { createTray, refreshTray, registerSummonKey } from './tray';
import { ui } from './ui';

const WATCHDOG_MS = 5000;
const MAKE_WAY_MS = 30_000;

/**
 * Only one buddy at a time: a second launch quits and brings the first one forward. After
 * "Restart Jarvis" it is the first one that quits, once the second asks for her place. The
 * second waits here, before Electron opens the profile that both of them use.
 */
function mayStart(): boolean {
  const pause = new Int32Array(new SharedArrayBuffer(4));
  const deadline = Date.now() + MAKE_WAY_MS;
  while (!app.requestSingleInstanceLock({ replaces: replacesKoi })) {
    if (!replacesKoi || Date.now() > deadline) return false;
    Atomics.wait(pause, 0, 0, 200);
  }
  return true;
}

if (!mayStart()) {
  app.quit();
} else {
  app.on('second-instance', (_e, _argv, _folder, launch) => {
    if (!(launch as { replaces?: boolean } | null)?.replaces) return summon();
    handOverReminders();
    app.quit();
  });
  app.whenReady().then(() => {
    registerIpc();
    registerSummonKey();
    whenShowChanges(refreshTray);
    takeOverReminders();
    // After a restart the keyboard stays with the app being used.
    createWindow(!replacesKoi);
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
      resyncLyrics();
    };
    powerMonitor.on('resume', afterWake);
    powerMonitor.on('unlock-screen', afterWake);
    setInterval(watchdog, WATCHDOG_MS);
    // The line being sung shows under her while music plays.
    startLyrics();
    // Reminders set with Jarvis pop up in her bubble (Windows shows a notification too).
    jarvis.watchReminders(showReminder, snoozedElsewhere);
    // Unless a launcher is still starting Jarvis; then the startup watch warms it.
    if (!jarvisStarting) void warmJarvis();
  });
  app.on('child-process-gone', (_e, details) => {
    if (details.type === 'GPU' && ui.win) recreateWindow();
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

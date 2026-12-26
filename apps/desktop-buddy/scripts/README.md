# Testing with nothing on the screen

The real Koi and the real dashboard run for a test, but no window, tray icon, notification or sound reaches the desktop, and the mouse and keyboard stay with whoever is using the computer. The Koi and the Jarvis they have open carry on as before.

```powershell
cd apps\desktop-buddy
node scripts\hidden.cjs               # a short check: settings, two monitors, lyrics, the dashboard
node scripts\hidden.cjs my-steps.cjs  # your own steps
```

Koi is built from her source first when it has changed. That build is kept apart from `out`, which the open Koi runs from. The dashboard part needs a built dashboard (`npm run build` in `frontend`) and the repo's `.venv`. Pictures go to a new temporary folder, or to `HIDDEN_SHOTS`; the last line says where.

## Your own steps

Keep the file outside the repo unless it is worth keeping. `hidden-check.cjs` is a longer example.

```js
module.exports = async ({ openKoi, openDashboard, check, until, sleep }) => {
  const koi = await openKoi({
    settings: { theme: 'dark' },
    monitors: [
      { label: 'Desk', width: 1920, height: 1080 },
      { label: 'Laptop', x: 1920, width: 1280, height: 720, scale: 1.5 },
    ],
  });
  const settings = await koi.openSettings(); // a Playwright page
  await settings.locator('.settings-nav button', { hasText: 'Lyrics' }).click();
  check('two monitors', (await koi.monitors()).length === 2);
  await koi.shot('settings');
};
```

| Koi                                                      | What it does                                                                                        |
| -------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| `koi.window('koi')`, `'settings'`, `'lyrics'`            | The page of that window once it shows, to click, type and read with Playwright                      |
| `koi.windows()`                                          | Every window, front to back: place, size, monitor, whether it shows, has the keyboard, takes clicks |
| `koi.shot('settings')`, `koi.desktop()`                  | A picture of one window, or of all monitors with every window in its place                          |
| `koi.pointer.click(x, y)`, `.drag(from, to)`             | The mouse in screen coordinates. It says which window the press landed in, or `null`                |
| `koi.where('koi', '.sprite-row')`                        | Where something is on the screen, for the pointer                                                   |
| `koi.clickAway()`, `koi.moveByHand(name, x, y)`          | A press in another app; a window dragged by its title bar                                           |
| `koi.setMonitors([...])`                                 | Plugs monitors in or out, or changes them. Give them an `id` to say which is which                  |
| `koi.menu('tray')`, `koi.pick('popup', 'Size', 'Large')` | Reads her menus and picks from them. `popup` is her right-click menu, once it is open               |
| `koi.shortcut()`                                         | Win+Alt+J                                                                                           |
| `koi.tell('/mock/lyrics', {...})`                        | Changes what the stand-in Jarvis says; see `mock-jarvis.cjs`                                        |
| `koi.refused()`                                          | What she tried to do to the computer: notifications, links, programs, other servers                 |

`openDashboard()` starts the real server on an empty profile and gives `page`, `url`, `shot()`, `output()` and `refused()`. The model is a stand-in: `reply: (messages) => 'text'`, or `{ tool: 'reminder_set', arguments: {...} }` to have Jarvis call a tool. `model: '...'` uses that model on the real Ollama, which keeps the graphics card busy, so ask first. `openKoi({ url: dashboard.url })` puts Koi on that server.

`openKoi({ launcher: 'launcher.vbs' })` adds what the desktop launcher adds to her menus, without running it. The server can restart, from the dashboard or with **Restart Jarvis** in the tray. Her part of that restart is a new Koi, which the test opens with `openKoi({ replaces: koi })` once `koi.refused()` shows the launcher; `restart.cjs` does all of it. `koi.answerWith(1)` presses the second button of her questions.

`drive.cjs`, `messages-reminders.cjs`, `lyrics-looks.cjs` and `lyrics-settings.cjs` run hidden too, and so do `music-settings.cjs` and `music-youtube.cjs` when given to `hidden.cjs`. A new script gets the same with `const { electron } = require('./hidden.cjs')` in place of Playwright's `_electron`. `lyrics-timing.cjs` and `lyrics-controls.cjs` do **not**: they need the real desktop and the running Jarvis, and put Koi on the screen.

## What keeps it safe

- It does not start with a profile outside the temporary folder, on port 8000 or on the port of the running Jarvis.
- Koi reaches only the test Jarvis, so pictures from the internet stay empty. The server gets an empty home folder, none of the keys in the environment, and an error when it opens the user's own `.openjarvis`.
- Neither starts other programs. For the server that covers notifications, music and opening apps; the one it starts to restart itself is hidden in the same way. The server also presses no keys, leaves the volume, windows and clipboard alone, and writes nothing to the registry.
- If a window does show on the real screen, Koi closes at once with exit code 86. She also closes when her test is gone (88).
- Everything it started is closed and removed at the end, also when the test is killed, and after 20 minutes at the latest.

## What it cannot show

Look at these on the real desktop before saying they work:

- How Windows draws clear windows, shadows and window edges, and what covers what among other apps.
- Real focus: which app gets the keyboard, and whether Koi takes it from a full-screen game.
- Dictation in the dashboard. A test server does not download the speech model.
- Clicks that pass through her to the app below. `clickThrough` only tells what she asked Windows for.
- What Windows does itself when a monitor goes or its scaling changes, such as moving or resizing windows. Here they stay put until her own code moves them.
- Notifications, the tray icon, the real menus, the shortcut, sound, and reading what is playing.
- Copying to and from other apps. Ctrl+C, Ctrl+X and Ctrl+V do nothing here, so that the real clipboard is left alone.
- Speed. She is drawn without the graphics card's help for the window.

A picture that Playwright takes itself (`page.screenshot()`) comes out at 100%, whatever the monitor's scaling. Use `koi.shot()` for that.

/** What the pages can ask of the main process; see preload/index.ts for the other side. */
import { app, BrowserWindow, ipcMain, shell } from 'electron';
import { cleanLook, isSongLink } from '@shared/lyricsLook';
import type { MusicRequest, MusicSettings, PlaylistChange, PlaylistRequest } from '@shared/music';
import {
  clampSpriteScale,
  type LyricsSettings,
  type ProviderId,
  type ReplyEvent,
  type SecretName,
  type Settings,
  type WaitingReminder,
} from '@shared/types';
import { dragWindow, feetNow, hideBuddy, layout, nudgeScale } from './buddyWindow';
import { agent, forgetProvider, jarvis, stopMusic, store, warmJarvis } from './context';
import { JarvisCutOffError, JarvisOfflineError } from './jarvis/client';
import { startJarvis } from './jarvis/launch';
import {
  lyricsError,
  nudgeFromPage,
  previewLyrics,
  previewState,
  reconnectLyrics,
  resyncLyrics,
  shownLyrics,
  songCover,
  songDetails,
  startLyrics,
  stopPreview,
} from './lyrics';
import { syncLyricsWindow } from './lyricsWindow';
import { musicError, openYouTubeSignIn, openYouTubeSwitch } from './music';
import { createProvider } from './providers';
import { dismissReminder, snoozeReminder, waitingReminders } from './reminders';
import { closeSettings, isSettingsOpen, showSettings, toggleSettings } from './settingsWindow';
import { JARVIS_READY, offlineReply, pageReady, untilJarvisStarted } from './startup';
import { popupBuddyMenu, summonLabel } from './tray';
import { broadcastSettings, scale, screens, sendMood, sendReplyText, ui } from './ui';

/** Stops the reply being made, if any. */
let replying: AbortController | null = null;

export function registerIpc(): void {
  ipcMain.handle('buddy:send', async (_e, text: string): Promise<ReplyEvent> => {
    let toolRan = false;
    let sent = false;
    let written = '';
    const stop = new AbortController();
    replying = stop;
    try {
      await untilJarvisStarted(stop.signal);
      stop.signal.throwIfAborted();
      sent = true;
      const reply = await agent.handle(
        text,
        (mood) => {
          toolRan ||= mood === 'working';
          sendMood(mood);
        },
        stop.signal,
        (soFar) => {
          written = soFar;
          sendReplyText(soFar);
        },
      );
      sendMood('happy');
      return { text: reply };
    } catch (e) {
      if (stop.signal.aborted) {
        sendMood('idle');
        // What was already there to read stays there.
        if (written.trim()) return { text: written.trim(), stopped: true, mayHaveActed: toolRan };
        const text = sent ? 'Stopped.' : 'Stopped. Jarvis is still starting.';
        return { text, stopped: true, notice: true, mayHaveActed: toolRan };
      }
      sendMood('sad');
      if (e instanceof JarvisOfflineError) return offlineReply();
      return {
        text: e instanceof Error ? e.message : String(e),
        error: true,
        mayHaveActed: toolRan || e instanceof JarvisCutOffError,
      };
    } finally {
      if (replying === stop) replying = null;
    }
  });
  ipcMain.on('buddy:stop', () => replying?.abort());

  ipcMain.handle('reminders:get', (): WaitingReminder[] => waitingReminders());
  ipcMain.on('reminders:dismiss', (_e, id: unknown) => dismissReminder(id));
  ipcMain.on('reminders:open-page', () => {
    const base = store.get().jarvisUrl.trim().replace(/\/+$/, '');
    if (/^https?:\/\//i.test(base)) void shell.openExternal(`${base}/reminders`);
  });
  ipcMain.handle('reminders:snooze', async (_e, id: unknown, choice: unknown): Promise<string> => {
    try {
      return await snoozeReminder(id, choice);
    } catch (e) {
      if (e instanceof JarvisOfflineError) throw new Error('Start Jarvis to snooze this.');
      throw e;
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

  ipcMain.handle('screens:get', () => screens());
  ipcMain.handle('settings:get', () => store.get());
  ipcMain.handle('settings:update', (_e, patch: Partial<Settings>) => {
    if (patch.spriteScale !== undefined) patch.spriteScale = clampSpriteScale(patch.spriteScale);
    if (patch.lyricsLook !== undefined) patch.lyricsLook = cleanLook(patch.lyricsLook);
    const before = scale();
    const next = store.update(patch);
    if (next.spriteScale !== before) layout();
    if (patch.lyricsLook !== undefined) syncLyricsWindow();
    if (patch.jarvisUrl !== undefined && !ui.hiddenByUser) startLyrics();
    broadcastSettings();
    return next;
  });
  ipcMain.handle('secrets:status', () => store.secretStatus());
  ipcMain.handle('secrets:set', (_e, name: SecretName, value: string) => {
    store.setSecret(name, value);
    forgetProvider();
    if (name === 'jarvis') reconnectLyrics();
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
  const music = async <T>(run: () => Promise<T>): Promise<T> => {
    try {
      return await run();
    } catch (e) {
      throw musicError(e);
    }
  };
  ipcMain.handle('music:status', () => music(() => jarvis.musicStatus()));
  ipcMain.handle('music:play', (_e, what: MusicRequest) => music(() => jarvis.playMusic(what)));
  ipcMain.handle('music:pause', () => music(() => jarvis.pauseMusic()));
  ipcMain.handle('music:resume', () => music(() => jarvis.resumeMusic()));
  ipcMain.handle('music:next', () => music(() => jarvis.nextMusic()));
  ipcMain.handle('music:search', (_e, query: string) => music(() => jarvis.searchMusic(query)));
  ipcMain.handle('music:songs', (_e, words: string) =>
    music(() => jarvis.findMusic(words, 'songs')),
  );
  ipcMain.handle('music:playlists', (_e, words: string) =>
    music(() => jarvis.findMusic(words, 'playlists')),
  );
  ipcMain.handle('music:playlist', (_e, link: string) => music(() => jarvis.playlist(link)));
  ipcMain.handle('music:playPlaylist', (_e, what: PlaylistRequest) =>
    music(() => jarvis.playPlaylist(what)),
  );
  ipcMain.handle('music:changePlaylist', (_e, change: PlaylistChange) =>
    music(() => jarvis.changePlaylist(change)),
  );
  ipcMain.handle('music:account', () => music(() => jarvis.youtubeAccount()));
  ipcMain.handle('music:signIn', () => music(openYouTubeSignIn));
  ipcMain.handle('music:signOut', () => music(() => jarvis.youtubeSignOut()));
  ipcMain.handle('music:switchOn', () => music(openYouTubeSwitch));
  ipcMain.handle('music:ownPlaylists', () => music(() => jarvis.ownPlaylists()));
  ipcMain.handle('music:ownSongs', (_e, words: string) => music(() => jarvis.findOwnSongs(words)));
  ipcMain.handle('music:previous', () => music(() => jarvis.previousMusic()));
  ipcMain.handle('music:shuffle', (_e, on: boolean) => music(() => jarvis.shuffleMusic(on)));
  ipcMain.handle('music:seek', (_e, seconds: number) => music(() => jarvis.seekMusic(seconds)));
  ipcMain.handle('music:preview', (_e, page: string) => music(() => jarvis.previewMusic(page)));
  ipcMain.handle('music:settings', (_e, patch: Partial<MusicSettings>) =>
    music(() => jarvis.musicSettings(patch)),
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
    resyncLyrics();
    return shownLyrics();
  });
  ipcMain.handle('lyrics:cover', () => songCover());
  ipcMain.handle('lyrics:details', () => songDetails());
  ipcMain.on('lyrics:open', (_e, url: unknown) => {
    if (typeof url === 'string' && isSongLink(url)) void shell.openExternal(url);
  });
  ipcMain.on('lyrics:nudge', (_e, deltaMs: unknown) => nudgeFromPage(deltaMs));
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

  ipcMain.on('buddy:ready', () => pageReady());
  ipcMain.handle('buddy:shortcut', () => summonLabel());
  ipcMain.on('buddy:menu', () => void popupBuddyMenu());
  ipcMain.on('size:nudge', (_e, steps: number) => nudgeScale(Math.sign(Number(steps) || 0)));
  ipcMain.on('settings-window:toggle', () => toggleSettings());
  ipcMain.on('settings-window:close', (_e, refocus: boolean) => closeSettings(Boolean(refocus)));
  ipcMain.on('settings-window:ready', () => showSettings());
  ipcMain.handle('settings-window:is-open', () => isSettingsOpen());
  ipcMain.handle('window:placement', () => feetNow());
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

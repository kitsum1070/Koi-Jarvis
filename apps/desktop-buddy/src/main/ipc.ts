/** What the pages can ask of the main process; see preload/index.ts for the other side. */
import { app, BrowserWindow, ipcMain, shell } from 'electron';
import { cleanLook, isSongLink } from '@shared/lyricsLook';
import {
  clampSpriteScale,
  type LyricsSettings,
  type ProviderId,
  type ReplyEvent,
  type SecretName,
  type Settings,
} from '@shared/types';
import { dragWindow, feetNow, hideBuddy, layout, nudgeScale } from './buddyWindow';
import { agent, forgetProvider, jarvis, stopMusic, store, warmJarvis } from './context';
import { JarvisOfflineError } from './jarvis/client';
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
import { createProvider } from './providers';
import { closeSettings, isSettingsOpen, showSettings, toggleSettings } from './settingsWindow';
import { JARVIS_READY, offlineReply, pageReady, untilJarvisStarted } from './startup';
import { popupBuddyMenu, summonLabel } from './tray';
import { broadcastSettings, scale, sendMood, ui } from './ui';

export function registerIpc(): void {
  ipcMain.handle('buddy:send', async (_e, text: string): Promise<ReplyEvent> => {
    try {
      await untilJarvisStarted();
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
  ipcMain.on('buddy:menu', () => popupBuddyMenu());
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

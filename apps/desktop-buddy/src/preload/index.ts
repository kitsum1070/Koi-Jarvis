import { contextBridge, ipcRenderer } from 'electron';
import type { Point } from '@shared/placement';
import type { LookupResult, TextResult } from '@shared/translate';
import type {
  BuddyMood,
  LyricsPreviewState,
  LyricsSettings,
  LyricsView,
  ProviderId,
  ReplyEvent,
  SecretName,
  SecretStatus,
  Settings,
  SongDetails,
  StartpageStatus,
} from '@shared/types';

export interface MusicStatus {
  playing: boolean;
  title: string | null;
  volume: number;
  defaultQuery: string;
}

const api = {
  send: (text: string): Promise<ReplyEvent> => ipcRenderer.invoke('buddy:send', text),
  onMood: (cb: (mood: BuddyMood) => void): (() => void) => {
    const handler = (_e: unknown, mood: BuddyMood) => cb(mood);
    ipcRenderer.on('buddy:mood', handler);
    return () => ipcRenderer.removeListener('buddy:mood', handler);
  },
  /** Messages the buddy says on her own, such as while Jarvis is starting. */
  onNotice: (cb: (reply: ReplyEvent) => void): (() => void) => {
    const handler = (_e: unknown, reply: ReplyEvent) => cb(reply);
    ipcRenderer.on('buddy:notice', handler);
    return () => ipcRenderer.removeListener('buddy:notice', handler);
  },
  /** Tells the main process the buddy is on screen and listening for notices. */
  ready: (): void => ipcRenderer.send('buddy:ready'),
  jarvis: {
    start: (): Promise<ReplyEvent> => ipcRenderer.invoke('jarvis:start'),
    isRunning: (): Promise<boolean> => ipcRenderer.invoke('jarvis:status'),
    /** Lets Jarvis load its model while the user is about to type. */
    warm: (): void => ipcRenderer.send('jarvis:warm'),
  },
  getSettings: (): Promise<Settings> => ipcRenderer.invoke('settings:get'),
  updateSettings: (patch: Partial<Settings>): Promise<Settings> =>
    ipcRenderer.invoke('settings:update', patch),
  secretStatus: (): Promise<SecretStatus> => ipcRenderer.invoke('secrets:status'),
  setSecret: (name: SecretName, value: string): Promise<SecretStatus> =>
    ipcRenderer.invoke('secrets:set', name, value),
  listModels: (id: ProviderId): Promise<string[]> => ipcRenderer.invoke('models:list', id),
  startpage: {
    status: (): Promise<StartpageStatus> => ipcRenderer.invoke('startpage:status'),
    sendCode: (email: string): Promise<void> => ipcRenderer.invoke('startpage:sendCode', email),
    verify: (email: string, code: string): Promise<StartpageStatus> =>
      ipcRenderer.invoke('startpage:verify', email, code),
    signOut: (): Promise<void> => ipcRenderer.invoke('startpage:signOut'),
  },
  music: {
    stop: (): Promise<boolean> => ipcRenderer.invoke('music:stop'),
    status: (): Promise<MusicStatus> => ipcRenderer.invoke('music:status'),
    settings: (patch: {
      volume?: number;
      defaultQuery?: string;
    }): Promise<{ volume: number; defaultQuery: string }> =>
      ipcRenderer.invoke('music:settings', patch),
  },
  /** The playing song and its lyrics, from Jarvis (see shared/lyrics.ts). */
  lyrics: {
    /** The song so far; also asks Jarvis for a fresh snapshot. */
    get: (): Promise<LyricsView> => ipcRenderer.invoke('lyrics:get'),
    onView: (cb: (view: LyricsView) => void): (() => void) => {
      const handler = (_e: unknown, view: LyricsView) => cb(view);
      ipcRenderer.on('lyrics:view', handler);
      return () => ipcRenderer.removeListener('lyrics:view', handler);
    },
    settings: (): Promise<LyricsSettings> => ipcRenderer.invoke('lyrics:settings'),
    updateSettings: (patch: Partial<LyricsSettings>): Promise<LyricsSettings> =>
      ipcRenderer.invoke('lyrics:update-settings', patch),
    clear: (): Promise<void> => ipcRenderer.invoke('lyrics:clear'),
    /** The playing song's cover art as a data URL; empty when the player gave none. */
    cover: (): Promise<string> => ipcRenderer.invoke('lyrics:cover'),
    /** Year, album and YouTube Music page of the playing song; null when unknown. */
    details: (): Promise<SongDetails | null> => ipcRenderer.invoke('lyrics:details'),
    /** Opens a song link from the card in the browser (only music service links). */
    open: (url: string): void => ipcRenderer.send('lyrics:open', url),
    /** Shows this song's lyrics half a second earlier (1) or later (-1). */
    nudge: (way: 1 | -1): void => ipcRenderer.send('lyrics:nudge', way),
    /** Shows a short made-up song in place of the real one, or (false) ends it early. */
    preview: (on = true): void => ipcRenderer.send('lyrics:preview', on),
    previewState: (): Promise<LyricsPreviewState> => ipcRenderer.invoke('lyrics:preview-state'),
    onPreview: (cb: (state: LyricsPreviewState) => void): (() => void) => {
      const handler = (_e: unknown, state: LyricsPreviewState) => cb(state);
      ipcRenderer.on('lyrics:previewing', handler);
      return () => ipcRenderer.removeListener('lyrics:previewing', handler);
    },
    /** Her menu asked for the song card. */
    onCard: (cb: () => void): (() => void) => {
      const handler = () => cb();
      ipcRenderer.on('lyrics:card', handler);
      return () => ipcRenderer.removeListener('lyrics:card', handler);
    },
  },
  /** Translation into the language chosen in settings, through Jarvis. */
  translate: {
    lookup: (text: string): Promise<LookupResult> => ipcRenderer.invoke('translate:lookup', text),
    text: (text: string): Promise<TextResult> => ipcRenderer.invoke('translate:text', text),
  },
  /** Settings changed anywhere (settings panel, her right-click menu, Ctrl+scroll). */
  onSettings: (cb: (settings: Settings) => void): (() => void) => {
    const handler = (_e: unknown, settings: Settings) => cb(settings);
    ipcRenderer.on('settings:changed', handler);
    return () => ipcRenderer.removeListener('settings:changed', handler);
  },
  /** The shortcut or the tray brought her back; the message box should take the keyboard. */
  onFocusInput: (cb: () => void): (() => void) => {
    const handler = () => cb();
    ipcRenderer.on('buddy:focus-input', handler);
    return () => ipcRenderer.removeListener('buddy:focus-input', handler);
  },
  /** Her window lost the focus: the user clicked or switched somewhere else. */
  onWindowBlur: (cb: () => void): (() => void) => {
    const handler = () => cb();
    ipcRenderer.on('window:blurred', handler);
    return () => ipcRenderer.removeListener('window:blurred', handler);
  },
  /** Settings have a window of their own, opened from her gear or menus. */
  settingsWindow: {
    toggle: (): void => ipcRenderer.send('settings-window:toggle'),
    /** `refocus` gives the keyboard back to her (Esc, Done); a click elsewhere leaves it there. */
    close: (refocus: boolean): void => ipcRenderer.send('settings-window:close', refocus),
    /** The settings page has drawn the panel, so the window can show. */
    ready: (): void => ipcRenderer.send('settings-window:ready'),
    isOpen: (): Promise<boolean> => ipcRenderer.invoke('settings-window:is-open'),
    /** For the settings page: draw the panel, or drop it once the window is hidden. */
    onOpen: (cb: (open: boolean) => void): (() => void) => {
      const handler = (_e: unknown, open: boolean) => cb(open);
      ipcRenderer.on('settings-window:open', handler);
      return () => ipcRenderer.removeListener('settings-window:open', handler);
    },
    /** For her page: settings opened or closed, and whether the keyboard comes back to her. */
    onChanged: (cb: (state: { open: boolean; refocus: boolean }) => void): (() => void) => {
      const handler = (_e: unknown, state: { open: boolean; refocus: boolean }) => cb(state);
      ipcRenderer.on('settings-window:changed', handler);
      return () => ipcRenderer.removeListener('settings-window:changed', handler);
    },
  },
  /** The global shortcut that brings her back, e.g. "Win+Alt+J"; empty if none was free. */
  shortcut: (): Promise<string> => ipcRenderer.invoke('buddy:shortcut'),
  showMenu: (): void => ipcRenderer.send('buddy:menu'),
  /** One visible size bigger (1) or smaller (-1). */
  nudgeSize: (steps: 1 | -1): void => ipcRenderer.send('size:nudge', steps),
  setPassthrough: (ignore: boolean): void => ipcRenderer.send('window:passthrough', ignore),
  /** Where her feet are in the buddy column, in CSS pixels; see placement.ts. */
  getPlacement: (): Promise<Point> => ipcRenderer.invoke('window:placement'),
  /** Her feet moved inside the window, as she was dragged to an edge or resized there. */
  onPlacement: (cb: (feet: Point) => void): (() => void) => {
    const handler = (_e: unknown, feet: Point) => cb(feet);
    ipcRenderer.on('buddy:placement', handler);
    return () => ipcRenderer.removeListener('buddy:placement', handler);
  },
  dragWindow: (phase: 'start' | 'move' | 'end'): void => ipcRenderer.send('window:drag', phase),
  hide: (): void => ipcRenderer.send('window:hide'),
  quit: (): void => ipcRenderer.send('app:quit'),
};

export type BuddyApi = typeof api;

contextBridge.exposeInMainWorld('buddy', api);

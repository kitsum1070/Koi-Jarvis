import { contextBridge, ipcRenderer } from 'electron';
import type {
  MusicMatch,
  MusicRequest,
  MusicPatch,
  MusicSettings,
  MusicStatus,
  OwnPlaylist,
  Playlist,
  PlaylistChange,
  PlaylistMatch,
  PlaylistRequest,
  Song,
  YouTubeAccount,
} from '@shared/music';
import type { Point } from '@shared/placement';
import type { ScreenInfo } from '@shared/screens';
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
  WaitingReminder,
} from '@shared/types';

const api = {
  send: (text: string): Promise<ReplyEvent> => ipcRenderer.invoke('buddy:send', text),
  /** Stops the reply being made; `send` then resolves with `stopped`. */
  stop: (): void => ipcRenderer.send('buddy:stop'),
  onMood: (cb: (mood: BuddyMood) => void): (() => void) => {
    const handler = (_e: unknown, mood: BuddyMood) => cb(mood);
    ipcRenderer.on('buddy:mood', handler);
    return () => ipcRenderer.removeListener('buddy:mood', handler);
  },
  /** The reply so far while it is written; empty when it is taken back. `send` has the last word. */
  onReplyText: (cb: (text: string) => void): (() => void) => {
    const handler = (_e: unknown, text: string) => cb(text);
    ipcRenderer.on('buddy:reply-text', handler);
    return () => ipcRenderer.removeListener('buddy:reply-text', handler);
  },
  /** Messages the buddy says on her own, such as while Jarvis is starting. */
  onNotice: (cb: (reply: ReplyEvent) => void): (() => void) => {
    const handler = (_e: unknown, reply: ReplyEvent) => cb(reply);
    ipcRenderer.on('buddy:notice', handler);
    return () => ipcRenderer.removeListener('buddy:notice', handler);
  },
  /** Reminders that have come due and are not dismissed yet, newest first. */
  reminders: {
    get: (): Promise<WaitingReminder[]> => ipcRenderer.invoke('reminders:get'),
    onChange: (cb: (waiting: WaitingReminder[]) => void): (() => void) => {
      const handler = (_e: unknown, waiting: WaitingReminder[]) => cb(waiting);
      ipcRenderer.on('buddy:reminders', handler);
      return () => ipcRenderer.removeListener('buddy:reminders', handler);
    },
    dismiss: (id: number): void => ipcRenderer.send('reminders:dismiss', id),
    /** Opens the dashboard's Reminders page in the browser. */
    openPage: (): void => ipcRenderer.send('reminders:open-page'),
    /** Sets it again for one of SNOOZE_CHOICES, and resolves to what to say about it. */
    snooze: (id: number, choice: string): Promise<string> =>
      ipcRenderer.invoke('reminders:snooze', id, choice),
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
    settings: (patch: MusicPatch): Promise<MusicSettings> =>
      ipcRenderer.invoke('music:settings', patch),
    /** Resolves once it plays, to what is playing then: a newer request may have won. */
    play: (what: MusicRequest): Promise<MusicStatus> => ipcRenderer.invoke('music:play', what),
    pause: (): Promise<MusicStatus> => ipcRenderer.invoke('music:pause'),
    /** Carries on from a pause, or plays the last track again. */
    resume: (): Promise<MusicStatus> => ipcRenderer.invoke('music:resume'),
    next: (): Promise<MusicStatus> => ipcRenderer.invoke('music:next'),
    /** Goes to the song before, or to the start of this one after a few seconds. */
    previous: (): Promise<MusicStatus> => ipcRenderer.invoke('music:previous'),
    shuffle: (on: boolean): Promise<MusicStatus> => ipcRenderer.invoke('music:shuffle', on),
    seek: (seconds: number): Promise<MusicStatus> => ipcRenderer.invoke('music:seek', seconds),
    /** Plays part of a song while the music waits; an empty link ends it. */
    preview: (page: string): Promise<MusicStatus> => ipcRenderer.invoke('music:preview', page),
    /** Videos and live streams on YouTube. */
    search: (query: string): Promise<MusicMatch[]> => ipcRenderer.invoke('music:search', query),
    songs: (words: string): Promise<Song[]> => ipcRenderer.invoke('music:songs', words),
    playlists: (words: string): Promise<PlaylistMatch[]> =>
      ipcRenderer.invoke('music:playlists', words),
    playlist: (link: string): Promise<Playlist> => ipcRenderer.invoke('music:playlist', link),
    playPlaylist: (what: PlaylistRequest): Promise<MusicStatus> =>
      ipcRenderer.invoke('music:playPlaylist', what),
    /** Changes one of the user's playlists on YouTube, and gives it as it is then. */
    change: (change: PlaylistChange): Promise<Playlist & OwnPlaylist> =>
      ipcRenderer.invoke('music:changePlaylist', change),
    /** The user's own playlists, once signed in to YouTube. */
    account: {
      status: (): Promise<YouTubeAccount> => ipcRenderer.invoke('music:account'),
      /** Opens Google's page in the browser. */
      signIn: (): Promise<void> => ipcRenderer.invoke('music:signIn'),
      signOut: (): Promise<YouTubeAccount> => ipcRenderer.invoke('music:signOut'),
      /** Opens the page that lets the user's Google project use YouTube. */
      switchOn: (): Promise<void> => ipcRenderer.invoke('music:switchOn'),
      playlists: (): Promise<OwnPlaylist[]> => ipcRenderer.invoke('music:ownPlaylists'),
      songs: (words: string): Promise<Song[]> => ipcRenderer.invoke('music:ownSongs', words),
    },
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
  /** The connected monitors. */
  screens: {
    get: (): Promise<ScreenInfo[]> => ipcRenderer.invoke('screens:get'),
    onChange: (cb: (screens: ScreenInfo[]) => void): (() => void) => {
      const handler = (_e: unknown, screens: ScreenInfo[]) => cb(screens);
      ipcRenderer.on('screens:changed', handler);
      return () => ipcRenderer.removeListener('screens:changed', handler);
    },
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

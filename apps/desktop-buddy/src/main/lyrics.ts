/**
 * What the buddy knows about the playing song and its lyrics (see
 * shared/lyrics.ts), the sample song used to try a look without music, and the
 * lyrics actions her menus offer.
 */
import { app, type MenuItemConstructorOptions } from 'electron';
import {
  applyLyricsMessage,
  choiceName,
  initialLyricsView,
  lyricsStatusText,
  offsetReply,
  SONG_ONLY,
  songName,
  withConnection,
} from '@shared/lyrics';
import { SAMPLE_MS, sampleLyricsView } from '@shared/lyricsSample';
import type { LyricsPreviewState, LyricsView, SongDetails } from '@shared/types';
import { jarvis, store } from './context';
import { JarvisError, JarvisOfflineError, type LyricsWatch } from './jarvis/client';
import { isLocalAddress } from './jarvis/launch';
import { openSettings } from './settingsWindow';
import { sendAll, sendNotice } from './ui';

let lyricsView: LyricsView = initialLyricsView();
let lyricsWatch: LyricsWatch | null = null;
let lyricsUrl = '';

/** A made-up song playing for a moment, so the look can be tried without music. */
let preview: { view: LyricsView; timer: ReturnType<typeof setTimeout> } | null = null;

/** Called when whether lyrics show, or the connection to Jarvis, changes (the tray menu). */
let onShowChanged: () => void = () => {};

export function whenShowChanges(listener: () => void): void {
  onShowChanged = listener;
}

export function currentLyrics(): LyricsView {
  return lyricsView;
}

/** What the lyrics show: the preview while it plays, else the song playing. */
export function shownLyrics(): LyricsView {
  return preview?.view ?? lyricsView;
}

function setLyricsView(next: LyricsView): void {
  const before = lyricsView;
  if (next === before) return;
  lyricsView = next;
  // A song started while the sample shows: the user wants that song's lyrics.
  if (preview && next.track && next.track.key !== before.track?.key) stopPreview();
  if (!preview) sendAll('lyrics:view', next);
  sendPreviewState();
  if (before.show !== next.show || before.connection !== next.connection) onShowChanged();
}

export function previewLyrics(): void {
  if (preview) clearTimeout(preview.timer);
  const view = sampleLyricsView(Date.now());
  preview = { view, timer: setTimeout(() => stopPreview(), SAMPLE_MS) };
  sendAll('lyrics:view', view);
  sendPreviewState();
}

/** Ends the sample song early (or on time), and the real song's lyrics come back. */
export function stopPreview(): void {
  if (!preview) return;
  clearTimeout(preview.timer);
  preview = null;
  sendAll('lyrics:view', lyricsView);
  sendPreviewState();
}

export function previewState(): LyricsPreviewState {
  const v = lyricsView;
  const playing = v.connection === 'live' && v.track !== null && v.playback.status === 'playing';
  return { on: preview !== null, song: playing ? (v.track?.title ?? '') : '' };
}

let sentPreview = '';
function sendPreviewState(): void {
  const state = previewState();
  const key = JSON.stringify(state);
  if (key === sentPreview) return;
  sentPreview = key;
  sendAll('lyrics:previewing', state);
}

// The playing song's picture and details, fetched once each and kept for the song.
let coverFor: { id: string; data: Promise<string> } | null = null;
let detailsFor: { key: string; data: Promise<SongDetails | null> } | null = null;

export function songCover(): Promise<string> {
  const id = lyricsView.track?.cover ?? '';
  if (!id || preview) return Promise.resolve('');
  if (coverFor?.id !== id) {
    const data = jarvis.lyricsCover().catch(() => '');
    coverFor = { id, data };
    // A failed fetch is tried again next time.
    void data.then((d) => {
      if (!d && coverFor?.data === data) coverFor = null;
    });
  }
  return coverFor.data;
}

export function songDetails(): Promise<SongDetails | null> {
  const key = lyricsView.track?.key ?? '';
  if (!key || preview) return Promise.resolve(null);
  if (detailsFor?.key !== key) {
    const data = jarvis.lyricsDetails().catch(() => null);
    detailsFor = { key, data };
    void data.then((d) => {
      if (!d && detailsFor?.data === data) detailsFor = null;
    });
  }
  return detailsFor.data;
}

/** Watches Jarvis's lyrics stream while she is on screen (again after an address change). */
export function startLyrics(): void {
  const url = store.get().jarvisUrl;
  if (lyricsWatch && lyricsUrl === url) return;
  stopLyrics();
  lyricsUrl = url;
  // Jarvis on another PC would read that PC's music, not this one's.
  if (!isLocalAddress(url)) {
    setLyricsView(withConnection(initialLyricsView(), 'remote'));
    return;
  }
  lyricsWatch = jarvis.watchLyrics(
    (message) => setLyricsView(applyLyricsMessage(lyricsView, message, Date.now())),
    (state) => setLyricsView(withConnection(lyricsView, state)),
    { client: `desktop-buddy ${app.getVersion()}` },
  );
}

export function stopLyrics(): void {
  lyricsWatch?.stop();
  lyricsWatch = null;
  setLyricsView(withConnection(lyricsView, 'off'));
}

/** A new Jarvis key may open the lyrics stream it refused. */
export function reconnectLyrics(): void {
  if (!lyricsWatch) return;
  stopLyrics();
  startLyrics();
}

/** Asks Jarvis for a fresh snapshot, in case a page's clock fell behind or the PC slept. */
export function resyncLyrics(): void {
  lyricsWatch?.resync();
}

export function lyricsError(e: unknown): string {
  if (e instanceof JarvisOfflineError) return 'Lyrics need Jarvis running.';
  if (e instanceof JarvisError && e.status === 404) return 'Update Jarvis to use lyrics.';
  return e instanceof Error ? e.message : String(e);
}

/** Runs a lyrics action from her menu and says how it went in her bubble. */
async function lyricsAction(work: () => Promise<string | null>): Promise<void> {
  try {
    const text = await work();
    if (text) sendNotice({ text });
  } catch (e) {
    sendNotice({ text: lyricsError(e), error: true });
  }
}

export function setLyricsShown(show: boolean): void {
  void lyricsAction(async () => {
    await jarvis.lyricsDisplay(show);
    return null;
  });
}

const nudgeLyrics = (deltaMs: number) =>
  void lyricsAction(async () => offsetReply(await jarvis.lyricsOffset({ deltaMs })));

/** The page's timing keys: half a second either way, ignored while the sample plays. */
export function nudgeFromPage(deltaMs: unknown): void {
  const ms = Math.sign(Number(deltaMs) || 0) * 500;
  if (ms && !preview) nudgeLyrics(ms);
}

const resetLyrics = () =>
  void lyricsAction(async () => offsetReply(await jarvis.lyricsOffset({ reset: true })));

export const wrongLyrics = () =>
  void lyricsAction(async () => {
    const status = await jarvis.lyricsWrong();
    if (status === 'synced') return 'Trying other lyrics for this song.';
    if (status === 'plain') return 'Found other words for this song, but no timing.';
    return 'No other lyrics found, so they are hidden for this song.';
  });

const chooseLyrics = (ref: string) =>
  void lyricsAction(async () => {
    await jarvis.lyricsChoose(ref);
    return null; // they show at once
  });

const lookAgain = () =>
  void lyricsAction(async () => {
    await jarvis.lyricsLookAgain();
    return 'Looking for lyrics again.';
  });

/** Every set of lyrics found for the song, the one showing ticked. */
function choicesMenu(): MenuItemConstructorOptions[] {
  const items = new Map<string, MenuItemConstructorOptions>();
  for (const choice of lyricsView.lyrics.choices) {
    const name = choiceName(choice);
    // Copies that read the same here differ by a moment of timing at most.
    if (items.has(name) && !choice.shown) continue;
    items.set(name, {
      // "&" would underline the next letter instead of showing.
      label: name.replaceAll('&', '&&'),
      type: 'checkbox',
      checked: choice.shown,
      click: () => chooseLyrics(choice.ref),
    });
  }
  return [...items.values()];
}

const hideSongLyrics = (hidden: boolean) =>
  void lyricsAction(async () => {
    await jarvis.lyricsHideSong(hidden);
    return hidden ? 'Lyrics hidden for this song.' : 'Lyrics back on for this song.';
  });

/** The whole song's lyrics, in her bubble. */
const showFullLyrics = () =>
  void lyricsAction(async () => {
    const full = await jarvis.lyricsFull();
    const text = full.text.trim();
    if (!text) return 'No lyrics for this song.';
    const track = lyricsView.track;
    return track ? `${songName(track)}\n\n${text}` : text;
  });

/** Her Lyrics submenu: what the strip is doing, then the controls that apply now. */
export function lyricsMenu(): MenuItemConstructorOptions[] {
  const v = lyricsView;
  const live = v.connection === 'live';
  const song = live && v.show && v.track !== null;
  const status = v.lyrics.status;
  const timed = song && (status === 'synced' || status === 'hidden');
  const found = timed || (song && (status === 'plain' || status === 'instrumental'));
  const lookupOff = song && status === 'lookup_off';
  const choices = song ? choicesMenu() : [];
  return [
    ...(preview
      ? [{ label: 'Stop preview', click: () => stopPreview() }, { type: 'separator' as const }]
      : []),
    { label: lyricsStatusText(v), enabled: false },
    ...(lookupOff
      ? [
          {
            label: 'Turn on online lookup in Settings',
            click: () => openSettings(),
          },
        ]
      : []),
    { type: 'separator' },
    {
      label: 'Show lyrics',
      type: 'checkbox',
      checked: v.show,
      enabled: live,
      click: (item) => setLyricsShown(item.checked),
    },
    { label: 'Earlier by 0.5 s', enabled: timed, click: () => nudgeLyrics(500) },
    { label: 'Later by 0.5 s', enabled: timed, click: () => nudgeLyrics(-500) },
    {
      label: 'Reset timing',
      enabled: timed && v.lyrics.songOffsetMs !== 0,
      click: () => resetLyrics(),
    },
    { type: 'separator' },
    { label: 'Wrong lyrics', enabled: found, click: () => wrongLyrics() },
    {
      label: 'Choose lyrics',
      enabled: choices.some((c) => !c.checked),
      submenu: choices,
    },
    {
      // A video is only looked up when its title looks like a song's.
      label: status === 'not_song' ? 'Look for lyrics anyway' : 'Look again',
      enabled: song && !lookupOff && status !== 'loading' && status !== 'idle',
      click: () => lookAgain(),
    },
    v.lyrics.hidden
      ? { label: 'Show for this song', enabled: song, click: () => hideSongLyrics(false) }
      : { label: 'Hide for this song', enabled: timed, click: () => hideSongLyrics(true) },
    {
      label: 'Show full lyrics',
      enabled: timed || (song && v.lyrics.hasPlain),
      click: () => showFullLyrics(),
    },
    {
      // Also the way to the card when cover art is off and no picture shows.
      label: 'Song details',
      enabled: song && status !== 'hidden' && (status === 'synced' || SONG_ONLY.has(status)),
      click: () => sendAll('lyrics:card', true),
    },
  ];
}

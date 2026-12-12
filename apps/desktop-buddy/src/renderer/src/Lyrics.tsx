import { useEffect, useMemo, useState } from 'react';
import {
  initialLyricsView,
  lyricMoment,
  scriptLang,
  SONG_ONLY,
  stripAllowed,
  timedLines,
  type LyricMoment,
  type TimedLine,
} from '@shared/lyrics';
import { DEFAULT_LOOK, cleanLook, type LyricsLook } from '@shared/lyricsLook';
import type { LyricsView, Settings } from '@shared/types';

/** The language a line is drawn in: the song's, else from its own characters. */
export function lineLang(songLang: string, text: string): string {
  return songLang || scriptLang(text);
}

/** What the lyrics show: timed lines, just the song (no lyrics to sing along to), or nothing. */
export type LyricsMode = 'lines' | 'song' | null;

function modeOf(view: LyricsView, lines: readonly TimedLine[], moment: LyricMoment): LyricsMode {
  if (stripAllowed(view) && lines.length > 0) return moment.silent ? null : 'lines';
  const playing =
    view.playback.status === 'playing' ||
    (view.lyrics.status === 'no_timing' && view.playback.status !== 'paused');
  return view.connection === 'live' &&
    view.show &&
    !view.fullscreen &&
    view.track !== null &&
    playing &&
    SONG_ONLY.has(view.lyrics.status)
    ? 'song'
    : null;
}

export interface Lyrics {
  view: LyricsView;
  lines: TimedLine[];
  moment: LyricMoment;
  mode: LyricsMode;
}

/**
 * The playing song and the moment in it. The page keeps its own clock from each
 * playback anchor and wakes once, when the line next changes; CSS animates the
 * rest (the sung words lighting up, the bar filling through a break).
 */
export function useLyrics(): Lyrics {
  const [view, setView] = useState<LyricsView>(() => initialLyricsView());
  const [, setTick] = useState(0);

  useEffect(() => {
    let heard = false;
    const off = window.buddy.lyrics.onView((v) => {
      heard = true;
      setView(v);
    });
    // A new page asks for the song so far; anything heard meanwhile is newer.
    void window.buddy.lyrics.get().then((v) => {
      if (!heard) setView(v);
    });
    return off;
  }, []);

  // A hidden page's timers run late; look again as soon as it shows.
  useEffect(() => {
    const again = () => setTick((n) => n + 1);
    document.addEventListener('visibilitychange', again);
    return () => document.removeEventListener('visibilitychange', again);
  }, []);

  // The anchor's wall-clock stamp, turned into this page's monotonic clock once per anchor,
  // so a wall clock change later cannot move the lyrics.
  const anchorT0 = useMemo(
    () => performance.now() - Math.max(0, Date.now() - view.anchorAt),
    [view.anchorAt],
  );
  const pausedT0 = useMemo(
    () => (view.pausedAt ? performance.now() - Math.max(0, Date.now() - view.pausedAt) : 0),
    [view.pausedAt],
  );

  const linesKey = JSON.stringify(view.lyrics.lines);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const lines = useMemo(() => timedLines(view.lyrics.lines), [linesKey]);

  const t = performance.now();
  const moment = lyricMoment(view, lines, t - anchorT0, pausedT0 ? t - pausedT0 : 0);

  // One timer, to the next change; every render (a message, a tick) sets it afresh.
  useEffect(() => {
    if (moment.wakeInMs === null) return;
    const id = window.setTimeout(() => setTick((n) => n + 1), Math.ceil(moment.wakeInMs) + 2);
    return () => window.clearTimeout(id);
  });

  return { view, lines, moment, mode: modeOf(view, lines, moment) };
}

/** The lyrics look from settings, kept in step wherever it changes. */
export function useLyricsLook(): LyricsLook {
  const [look, setLook] = useState<LyricsLook>(DEFAULT_LOOK);
  useEffect(() => {
    const apply = (s: Settings) => setLook(cleanLook(s.lyricsLook));
    void window.buddy.getSettings().then(apply);
    return window.buddy.onSettings(apply);
  }, []);
  return look;
}

/** The playing song's cover art as a data URL, fetched once per picture. */
export function useCover(id: string, wanted: boolean): string {
  const [cover, setCover] = useState<{ id: string; data: string }>({ id: '', data: '' });
  useEffect(() => {
    if (!id || !wanted) return;
    let live = true;
    void window.buddy.lyrics.cover().then((data) => {
      if (live) setCover({ id, data });
    });
    return () => {
      live = false;
    };
  }, [id, wanted]);
  return wanted && cover.id === id ? cover.data : '';
}

/**
 * A short made-up song to preview the lyrics look, for when nothing is
 * playing or the song playing has no lyrics.
 */
import { initialLyricsView } from './lyrics';
import type { LyricLine, LyricsView } from './types';

const SAMPLE_LINES: LyricLine[] = [
  { startMs: 1200, endMs: 4600, text: 'Streetlights hum a song we used to know' },
  { startMs: 4600, endMs: 8000, text: 'Paper lanterns drifting on the bay' },
  { startMs: 8000, endMs: 11400, text: 'Every window glowing soft and slow' },
  { startMs: 11400, endMs: 14800, text: 'Stay until the morning turns to grey' },
  { startMs: 20000, endMs: 23600, text: 'Hold the moment, let the rest go by' },
  { startMs: 23600, endMs: 27500, text: 'Lanterns rising, one more for the sky' },
];

/** How long the preview plays before the real song comes back. */
export const SAMPLE_MS = 29_000;

/** The preview, starting from its first second at wall clock `now`. */
export function sampleLyricsView(now: number): LyricsView {
  return {
    ...initialLyricsView('live'),
    track: {
      key: 'preview',
      title: 'Paper Lanterns',
      artist: 'Preview',
      durationMs: SAMPLE_MS,
      player: '',
      source: 'preview',
      album: '',
      cover: '',
      site: '',
    },
    playback: { status: 'playing', positionMs: 0, rate: 1, seq: 0 },
    anchorAt: now,
    lyrics: {
      status: 'synced',
      lines: SAMPLE_LINES,
      lang: 'en',
      offsetMs: 0,
      songOffsetMs: 0,
      provider: '',
      hasPlain: false,
      hidden: false,
      note: '',
      choices: [],
    },
  };
}

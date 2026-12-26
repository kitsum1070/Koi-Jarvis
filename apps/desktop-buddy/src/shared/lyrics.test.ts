import { describe, expect, it } from 'vitest';
import example from './lyrics-snapshot.example.json';
import {
  applyLyricsMessage,
  cssTiming,
  initialLyricsView,
  isGap,
  LEAD_MS,
  lineAt,
  lyricMoment,
  choiceName,
  lyricsStatusText,
  nextChange,
  offsetReply,
  PAUSE_HIDE_MS,
  positionAt,
  readsDownwards,
  rowsAround,
  scriptLang,
  stripNow,
  cjkPixelSize,
  timedLines,
  withConnection,
  type LyricMoment,
  type LyricRow,
} from './lyrics';
import type { LyricLine, LyricsChoice, LyricsView } from './types';

const raw: LyricLine[] = [
  { startMs: 2000, endMs: null, text: 'first line' },
  { startMs: 5000, endMs: null, text: 'second line' },
  { startMs: 9000, endMs: null, text: '♪' },
  { startMs: 12000, endMs: 14000, text: 'third line' },
  { startMs: 14100, endMs: null, text: 'too short' },
  { startMs: 14300, endMs: null, text: 'last line' },
];

const lines = timedLines(raw);

function live(extra: Partial<LyricsView> = {}): LyricsView {
  return {
    ...initialLyricsView('live'),
    track: {
      key: 'k',
      title: 'Song',
      artist: 'Band',
      durationMs: 60000,
      player: 'Spotify',
      source: 'windows',
      album: '',
      cover: '',
      site: '',
    },
    playback: { status: 'playing', positionMs: 0, rate: 1, seq: 1 },
    lyrics: {
      status: 'synced',
      lines: raw,
      lang: 'en',
      offsetMs: 0,
      songOffsetMs: 0,
      provider: 'local',
      hasPlain: false,
      hidden: false,
      note: '',
      choices: [],
    },
    ...extra,
  };
}

const choice = (extra: Partial<LyricsChoice> = {}): LyricsChoice => ({
  ref: 'lrclib:1',
  title: 'Song',
  artist: 'Band',
  durationMs: 184_900,
  lang: 'ko',
  timed: true,
  note: '',
  shown: false,
  ...extra,
});

describe('timed lines', () => {
  it('drops gaps and short lines, and ends each line', () => {
    expect(lines.map((l) => l.text)).toEqual([
      'first line',
      'second line',
      'third line',
      'last line',
    ]);
    expect(lines[0]).toMatchObject({ startMs: 2000, endMs: 5000 });
    // A gap marker ends the line before it.
    expect(lines[1]).toMatchObject({ startMs: 5000, endMs: 9000 });
    expect(lines[2]).toMatchObject({ startMs: 12000, endMs: 14000 });
    // Nothing after the last line: it shows for 8 s.
    expect(lines[3]).toMatchObject({ startMs: 14300, endMs: 22300 });
  });

  it('sorts lines and knows what a gap is', () => {
    const out = timedLines([
      { startMs: 3000, endMs: null, text: 'b' },
      { startMs: 1000, endMs: null, text: 'a' },
    ]);
    expect(out.map((l) => l.text)).toEqual(['a', 'b']);
    for (const t of ['', '  ', '♪', '♪ ♪', '...', '…']) expect(isGap(t)).toBe(true);
    expect(isGap('Oh')).toBe(false);
  });
});

describe('line at a position', () => {
  it('shows a line 150 ms early and hides it at its end', () => {
    expect(lineAt(lines, 2000 - LEAD_MS - 1, 0)).toBe(-1);
    expect(lineAt(lines, 2000 - LEAD_MS, 0)).toBe(0);
    expect(lineAt(lines, 4000, 0)).toBe(0);
    expect(lineAt(lines, 9000 - LEAD_MS, 0)).toBe(-1); // the break
    expect(lineAt(lines, 30000, 0)).toBe(-1); // after the last line
  });

  it('applies offsets, positive showing lines earlier', () => {
    expect(lineAt(lines, 1000, 1000)).toBe(0);
    expect(lineAt(lines, 2300, -500)).toBe(-1);
    expect(lineAt(lines, 2400, -500)).toBe(0);
  });

  it('predicts exactly when the line changes', () => {
    for (const offset of [0, 500, -700]) {
      let shown = lineAt(lines, 0, offset);
      let due = nextChange(lines, 0, offset);
      for (let t = 0; t <= 25000; t += 5) {
        const now = lineAt(lines, t, offset);
        if (now !== shown) {
          expect(due).not.toBeNull();
          expect(t - due!).toBeGreaterThanOrEqual(0);
          expect(t - due!).toBeLessThan(5);
          shown = now;
        }
        if (due !== null && t >= due) due = nextChange(lines, t, offset);
        else if (due === null) due = nextChange(lines, t, offset);
      }
      expect(nextChange(lines, 25000, offset)).toBeNull();
    }
  });

  it('runs the clock from the anchor at the player rate', () => {
    expect(positionAt({ status: 'playing', positionMs: 1000, rate: 2, seq: 0 }, 500)).toBe(2000);
    expect(positionAt({ status: 'paused', positionMs: 1000, rate: 1, seq: 0 }, 5000)).toBe(1000);
    expect(positionAt({ status: 'unknown', positionMs: 1000, rate: 1, seq: 0 }, 0)).toBeNull();
  });
});

describe('what the strip shows', () => {
  it('shows the line and when to look again', () => {
    const now = stripNow(live(), lines, 3000, 0);
    expect(now).toEqual({ index: 0, paused: false, wakeInMs: 5000 - LEAD_MS - 3000 });
  });

  it('dims a paused line, then hides it after 8 s', () => {
    const paused = live({ playback: { status: 'paused', positionMs: 3000, rate: 1, seq: 2 } });
    expect(stripNow(paused, lines, 99999, 1000)).toEqual({
      index: 0,
      paused: true,
      wakeInMs: PAUSE_HIDE_MS - 1000,
    });
    expect(stripNow(paused, lines, 99999, PAUSE_HIDE_MS).index).toBe(-1);
  });

  it('shows nothing unless lyrics are on, timed and live', () => {
    for (const view of [
      live({ show: false }),
      live({ fullscreen: true }),
      live({ connection: 'offline' }),
      live({ track: null }),
      live({ playback: { status: 'unknown', positionMs: 0, rate: 1, seq: 1 } }),
      live({ lyrics: { ...live().lyrics, status: 'plain' } }),
    ]) {
      expect(stripNow(view, lines, 3000, 0).index).toBe(-1);
    }
  });

  it('tags a line by its script', () => {
    expect(scriptLang('夜に駆ける')).toBe('ja');
    expect(scriptLang('사랑해')).toBe('ko');
    expect(scriptLang('晴天')).toBe('zh');
    expect(scriptLang('Hello')).toBe('');
  });

  it('keeps columns for songs in scripts written downwards', () => {
    const l = (...texts: string[]) => texts.map((text) => ({ text }));
    expect(readsDownwards(l('天空好想下雨', '我會唱歌給你聽'), '')).toBe(true);
    expect(readsDownwards(l('夜に駆ける', 'Oh baby', '사랑해'), '')).toBe(true);
    expect(readsDownwards(l('Paper lanterns', 'drifting on the bay'), '紙燈籠')).toBe(false);
    expect(readsDownwards(l('Привет', 'мир'), '')).toBe(false);
    // Mostly English with a Chinese line runs across.
    expect(readsDownwards(l('Hello', 'world', '你好'), '')).toBe(false);
    // With no lines yet, the title decides; with no letters at all, columns stay.
    expect(readsDownwards([], 'Quiet Lantern')).toBe(false);
    expect(readsDownwards([], '晴天')).toBe(true);
    expect(readsDownwards(l('♪'), '')).toBe(true);
  });
});

describe('the view from stream messages', () => {
  const snapshot = {
    type: 'snapshot',
    v: 1,
    show: true,
    fullscreen: false,
    available: true,
    track: {
      key: 'k',
      title: 'Song',
      artist: 'Band',
      durationMs: 60000,
      player: 'Spotify',
      source: 'windows',
    },
    playback: { status: 'playing', positionMs: 7400, rate: 1, seq: 41 },
    lyrics: {
      status: 'synced',
      lang: 'en',
      offsetMs: 0,
      provider: 'lrclib',
      lines: raw,
      hasPlain: true,
    },
  };

  it('takes a snapshot whole and stamps the anchor', () => {
    const view = applyLyricsMessage(initialLyricsView('offline'), snapshot, 1000);
    expect(view.connection).toBe('live');
    expect(view.track?.title).toBe('Song');
    expect(view.playback.positionMs).toBe(7400);
    expect(view.anchorAt).toBe(1000);
    expect(view.lyrics.lines).toHaveLength(raw.length);
  });

  it('keeps when a pause started through heartbeats', () => {
    let view = applyLyricsMessage(initialLyricsView(), snapshot, 1000);
    view = applyLyricsMessage(
      view,
      { type: 'playback', status: 'paused', positionMs: 8000, rate: 1, seq: 42 },
      2000,
    );
    expect(view.pausedAt).toBe(2000);
    view = applyLyricsMessage(
      view,
      { type: 'playback', status: 'paused', positionMs: 8000, rate: 1, seq: 43 },
      17000,
    );
    expect(view.pausedAt).toBe(2000);
    expect(view.anchorAt).toBe(17000);
    view = applyLyricsMessage(
      view,
      { type: 'playback', status: 'playing', positionMs: 8000, rate: 1, seq: 44 },
      18000,
    );
    expect(view.pausedAt).toBe(0);
  });

  it('takes cover art news for the same song only', () => {
    let view = applyLyricsMessage(initialLyricsView(), snapshot, 1000);
    expect(view.track?.cover).toBe('');
    view = applyLyricsMessage(
      view,
      { type: 'track', track: { key: 'k', title: 'Song', artist: 'Band', cover: 'abc' } },
      2000,
    );
    expect(view.track?.cover).toBe('abc');
    expect(view.anchorAt).toBe(1000);
    const other = { type: 'track', track: { key: 'other', title: 'X', cover: 'def' } };
    expect(applyLyricsMessage(view, other, 3000)).toBe(view);
  });

  it('follows display and lyrics messages, and ignores what it does not know', () => {
    let view = applyLyricsMessage(initialLyricsView(), snapshot, 1000);
    view = applyLyricsMessage(view, { type: 'display', show: false }, 2000);
    expect(view.show).toBe(false);
    view = applyLyricsMessage(view, { type: 'lyrics', status: 'loading', lines: [] }, 3000);
    expect(view.lyrics.status).toBe('loading');
    expect(applyLyricsMessage(view, { type: 'karaoke', x: 1 }, 4000)).toBe(view);
    expect(applyLyricsMessage(view, 'nonsense', 4000)).toBe(view);
    const odd = applyLyricsMessage(
      view,
      { type: 'lyrics', status: 'wat', lines: [{ startMs: 'x' }, 3] },
      5000,
    );
    expect(odd.lyrics.status).toBe('none');
    expect(timedLines(odd.lyrics.lines)).toEqual([]);
  });

  it('explains in her menu why nothing shows', () => {
    expect(lyricsStatusText(live())).toBe('Song · Band');
    expect(lyricsStatusText(withConnection(live(), 'offline'))).toBe('Lyrics need Jarvis running');
    expect(lyricsStatusText(withConnection(live(), 'update'))).toBe('Update Jarvis to show lyrics');
    expect(lyricsStatusText(live({ track: null }))).toBe('Nothing playing');
    expect(lyricsStatusText(live({ lyrics: { ...live().lyrics, status: 'plain' } }))).toBe(
      'Words found, but no timing',
    );
    const text = (lyrics: Partial<LyricsView['lyrics']>) =>
      lyricsStatusText(live({ lyrics: { ...live().lyrics, ...lyrics } }));
    expect(text({ status: 'plain', note: 'other_recording' })).toBe(
      'Words found, but timed for another recording',
    );
    expect(text({ note: 'romanised' })).toBe('Song · Band (romanised)');
    expect(text({ status: 'none' })).toBe('No lyrics found for this song');
    // Lyrics marked wrong are still listed, but there is no doubt about those.
    expect(text({ status: 'none', choices: [choice()] })).toBe('No lyrics found for this song');
    expect(text({ status: 'none', choices: [choice({ note: 'unsure' })] })).toBe(
      'Not sure which lyrics are right',
    );
    expect(lyricsStatusText(live({ lyrics: { ...live().lyrics, status: 'lookup_off' } }))).toBe(
      'Online lookup is off',
    );
  });

  it('names a set of lyrics by what tells it from the others', () => {
    expect(choiceName(choice())).toBe('Song · Band · 3:05 · Korean');
    expect(choiceName(choice({ note: 'romanised', timed: false }))).toBe(
      'Song · Band · 3:05 · Korean, romanised · words only',
    );
    expect(choiceName(choice({ artist: '', durationMs: null, lang: '?!' }))).toBe('Song');
  });

  it('says how far the song moved', () => {
    expect(offsetReply(500)).toBe('Lyrics 0.5 s earlier for this song.');
    expect(offsetReply(-1000)).toBe('Lyrics 1 s later for this song.');
    expect(offsetReply(0)).toBe('Lyrics timing reset for this song.');
  });
});

describe('Chinese pixel font size', () => {
  it('lands its 12px grid on whole screen pixels, a little taller than the 16px font', () => {
    for (const dpr of [1, 1.25, 1.5, 1.75, 2, 3]) {
      const { px, row } = cjkPixelSize(dpr);
      const screen = px * dpr;
      expect(Math.abs(screen / 12 - Math.round(screen / 12))).toBeLessThan(1e-9);
      expect(Math.abs(row * dpr - Math.round(row * dpr))).toBeLessThan(1e-9);
      expect(screen).toBeGreaterThanOrEqual(16 * dpr);
      expect(row).toBeGreaterThan(px);
    }
    expect(cjkPixelSize(1.25)).toEqual({ px: 19.2, row: 22.4 });
  });
});

describe('lyric moment', () => {
  const song = timedLines([
    { startMs: 6000, endMs: 9000, text: 'first' },
    { startMs: 9000, endMs: 11000, text: 'second' },
    { startMs: 20000, endMs: 24000, text: 'third' },
  ]);
  const view = (positionMs: number, status: 'playing' | 'paused' = 'playing'): LyricsView => ({
    ...initialLyricsView('live'),
    track: {
      key: 'k',
      title: 'Song',
      artist: 'Band',
      durationMs: 60000,
      player: '',
      source: 'windows',
      album: '',
      cover: '',
      site: '',
    },
    playback: { status, positionMs, rate: 1, seq: 1 },
    lyrics: {
      status: 'synced',
      lines: [],
      lang: 'en',
      offsetMs: 0,
      songOffsetMs: 0,
      provider: 'lrclib',
      hasPlain: false,
      hidden: false,
      note: '',
      choices: [],
    },
  });

  it('marks the intro and long breaks, not short ones', () => {
    const intro = lyricMoment(view(1000), song, 0, 0);
    expect(intro.index).toBe(-1);
    expect(intro.next).toBe(0);
    expect(intro.pause).toEqual({ fromMs: 0, toMs: 6000, intro: true });
    const singing = lyricMoment(view(7000), song, 0, 0);
    expect(singing.index).toBe(0);
    expect(singing.next).toBe(1);
    expect(singing.t).toBe(7000 + LEAD_MS);
    const gap = lyricMoment(view(14000), song, 0, 0);
    expect(gap.index).toBe(-1);
    expect(gap.pause).toEqual({ fromMs: 11000, toMs: 20000, intro: false });
    expect(lyricMoment(view(30000), song, 0, 0).pause).toBeNull();
  });

  it('draws nothing while paused away from a line', () => {
    expect(lyricMoment(view(14000, 'paused'), song, 0, 0).pause).toBeNull();
    const held = lyricMoment(view(7000, 'paused'), song, 0, 1000);
    expect(held.index).toBe(0);
    expect(held.paused).toBe(true);
  });

  it('turns song time into CSS timing at the playback rate', () => {
    expect(cssTiming(6000, 9000, 7500, 1)).toEqual({ durationMs: 3000, delayMs: -1500 });
    expect(cssTiming(6000, 9000, 5000, 2)).toEqual({ durationMs: 1500, delayMs: 500 });
  });
});

describe('rows around the moment', () => {
  const song = timedLines([
    { startMs: 6000, endMs: 9000, text: 'a' },
    { startMs: 9000, endMs: 11000, text: 'b' },
    { startMs: 20000, endMs: 24000, text: 'c' },
    { startMs: 24000, endMs: 28000, text: 'd' },
  ]);
  const at = (index: number, t: number, next: number, pause: LyricMoment['pause'] = null) =>
    ({
      index,
      t,
      next,
      last: index >= 0 ? index : next >= 0 ? next - 1 : song.length - 1,
      silent: false,
      pause,
      paused: false,
      wakeInMs: null,
      rate: 1,
    }) as LyricMoment;
  const names = (rows: LyricRow[]) =>
    rows.map((r) => (r.kind === 'break' ? 'break' : `${r.index}:${r.state}`));

  it('keeps one sung line above the current one', () => {
    expect(names(rowsAround(song, at(1, 9500, 2), 3, 1))).toEqual([
      '0:past',
      '1:current',
      '2:next',
    ]);
  });

  it('gives a long break its own row and starts at the top', () => {
    const pause = { fromMs: 11000, toMs: 20000, intro: false };
    expect(names(rowsAround(song, at(-1, 15000, 2, pause), 3, 1))).toEqual([
      '1:past',
      'break',
      '2:next',
    ]);
    const intro = { fromMs: 0, toMs: 6000, intro: true };
    expect(names(rowsAround(song, at(-1, 1000, 0, intro), 2, 0))).toEqual(['break', '0:next']);
  });

  it('stays on the line just sung in a short gap, and fills from the end', () => {
    expect(names(rowsAround(song, at(-1, 30000, -1), 3, 1))).toEqual([
      '1:past',
      '2:past',
      '3:past',
    ]);
  });
});

describe('the snapshot Jarvis sends', () => {
  it('fills every field of the view from the example snapshot', () => {
    const view = applyLyricsMessage(initialLyricsView('offline'), example, 5000);
    expect(view.connection).toBe('live');
    expect(view.track).toEqual(example.track);
    expect(view.playback).toEqual(example.playback);
    expect(view.lyrics).toEqual(example.lyrics);
    expect(view.anchorAt).toBe(5000);
  });
});

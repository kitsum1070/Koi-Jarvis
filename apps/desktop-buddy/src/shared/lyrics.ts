/**
 * The line being sung, worked out from where the player is.
 *
 * Jarvis sends the song's timed lines and, now and then, an anchor: where the
 * player was, whether it plays and how fast. The page keeps its own clock from
 * the anchor, so the line always comes from the position and never from
 * counting timers; a late timer only shows a line late, it never drifts.
 */
import type {
  LyricLine,
  LyricsChoice,
  LyricsConnection,
  LyricsContent,
  LyricsPlayback,
  LyricsStatus,
  LyricsTrack,
  LyricsView,
} from './types';

/** The stream's protocol version this buddy speaks. */
export const LYRICS_PROTOCOL = 1;
/** A line shows this long before its time: reading starts slightly before singing. */
export const LEAD_MS = 150;
/** A line that would be on screen for less than this is skipped, so fast passages do not flicker. */
export const MIN_ON_SCREEN_MS = 300;
/** A line with no end and nothing after it shows for this long. */
export const DEFAULT_LINE_MS = 8000;
/** A paused song keeps its line, dimmed, for this long. */
export const PAUSE_HIDE_MS = 8000;
/** One row of the 16px pixel font. */
const PIXEL_ROW = 16;
/** The Chinese pixel font (Cubic 11) is drawn on a grid of this many pixels per em. */
const CJK_GRID = 12;

/**
 * The Chinese pixel font's size and row height in CSS pixels on a screen with this many
 * screen pixels per CSS pixel. The font is crisp only at whole multiples of its grid, so it
 * takes the multiple nearest to a little taller than the 16px pixel font.
 */
export function cjkPixelSize(dpr: number): { px: number; row: number } {
  const ratio = dpr > 0 ? dpr : 1;
  const times = Math.max(1, Math.round((PIXEL_ROW * ratio * 1.15) / CJK_GRID));
  return { px: (CJK_GRID * times) / ratio, row: ((CJK_GRID + 2) * times) / ratio };
}

/** A line as shown: gaps removed, with the time it leaves the screen. */
export interface TimedLine {
  startMs: number;
  endMs: number;
  text: string;
}

const GAP_TEXT = /^[\s♪♫♬♩・·.…\-–_~*]*$/u;

/** Empty, `♪` or `...` lines mark a break in the singing. */
export function isGap(text: string): boolean {
  return GAP_TEXT.test(text);
}

/**
 * The lines worth showing, in order, each with its end: its own end time, else
 * the next line's start, else DEFAULT_LINE_MS after it starts. Gap lines end the
 * line before them. Lines that would show for under MIN_ON_SCREEN_MS are skipped.
 */
export function timedLines(lines: readonly LyricLine[]): TimedLine[] {
  const sorted = lines
    .filter((l) => Number.isFinite(l.startMs) && typeof l.text === 'string')
    .slice()
    .sort((a, b) => a.startMs - b.startMs);
  const out: TimedLine[] = [];
  for (let i = 0; i < sorted.length; i++) {
    const line = sorted[i]!;
    if (isGap(line.text)) continue;
    const next = sorted.slice(i + 1).find((l) => l.startMs > line.startMs);
    let end =
      line.endMs !== null && Number.isFinite(line.endMs) && line.endMs > line.startMs
        ? line.endMs
        : (next?.startMs ?? line.startMs + DEFAULT_LINE_MS);
    if (next) end = Math.min(end, next.startMs);
    if (end - line.startMs < MIN_ON_SCREEN_MS) continue;
    out.push({ startMs: line.startMs, endMs: end, text: line.text.trim() });
  }
  return out;
}

/** The last line starting at or before `t`, or -1. */
function lastStarted(lines: readonly TimedLine[], t: number): number {
  let lo = 0;
  let hi = lines.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (lines[mid]!.startMs <= t) {
      found = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return found;
}

/** Where the player is `elapsedMs` after the anchor; null when its position is unknown. */
export function positionAt(playback: LyricsPlayback, elapsedMs: number): number | null {
  if (playback.status === 'paused') return playback.positionMs;
  if (playback.status !== 'playing') return null;
  const rate = playback.rate > 0 ? playback.rate : 1;
  return playback.positionMs + Math.max(0, elapsedMs) * rate;
}

/**
 * The line showing at a player position, or -1 between lines, before the first
 * and after the last. `offsetMs` is every offset added up; positive shows lines earlier.
 */
export function lineAt(lines: readonly TimedLine[], positionMs: number, offsetMs: number): number {
  const t = positionMs + offsetMs + LEAD_MS;
  const i = lastStarted(lines, t);
  return i >= 0 && t < lines[i]!.endMs ? i : -1;
}

/** The player position at which the line showing next changes; null when nothing changes later. */
export function nextChange(
  lines: readonly TimedLine[],
  positionMs: number,
  offsetMs: number,
): number | null {
  const t = positionMs + offsetMs + LEAD_MS;
  const i = lastStarted(lines, t);
  let at = Infinity;
  if (i >= 0 && t < lines[i]!.endMs) at = lines[i]!.endMs;
  const next = lines[i + 1];
  if (next) at = Math.min(at, next.startMs);
  return Number.isFinite(at) ? at - offsetMs - LEAD_MS : null;
}

export interface StripNow {
  /** Index into the timed lines, or -1 for nothing. */
  index: number;
  /** The song is paused: the line shows dimmed. */
  paused: boolean;
  /** When to look again, in ms from now; null when nothing will change on its own. */
  wakeInMs: number | null;
}

const NOTHING: StripNow = { index: -1, paused: false, wakeInMs: null };

/** Whether the strip may show anything at all for this view. */
export function stripAllowed(view: LyricsView): boolean {
  return (
    view.connection === 'live' &&
    view.show &&
    !view.fullscreen &&
    view.track !== null &&
    view.lyrics.status === 'synced' &&
    (view.playback.status === 'playing' || view.playback.status === 'paused')
  );
}

/**
 * What the strip shows now. `sinceAnchorMs` is how long ago the playback anchor
 * arrived and `pausedForMs` how long the song has been paused, both measured
 * on the page's own monotonic clock.
 */
export function stripNow(
  view: LyricsView,
  lines: readonly TimedLine[],
  sinceAnchorMs: number,
  pausedForMs: number,
): StripNow {
  if (!stripAllowed(view) || lines.length === 0) return NOTHING;
  const position = positionAt(view.playback, sinceAnchorMs);
  if (position === null) return NOTHING;
  const offset = view.lyrics.offsetMs;
  const index = lineAt(lines, position, offset);
  if (view.playback.status === 'paused') {
    if (index < 0 || pausedForMs >= PAUSE_HIDE_MS) return NOTHING;
    return { index, paused: true, wakeInMs: Math.max(0, PAUSE_HIDE_MS - pausedForMs) };
  }
  const change = nextChange(lines, position, offset);
  const rate = view.playback.rate > 0 ? view.playback.rate : 1;
  return {
    index,
    paused: false,
    wakeInMs: change === null ? null : Math.max(0, (change - position) / rate),
  };
}

/** A stretch without singing at least this long shows as a break (a note, or dots). */
export const BREAK_MS = 4000;

/** Everything a lyrics design needs to draw the moment, with CSS animating what lies between. */
export interface LyricMoment extends StripNow {
  /**
   * Song time now as the lines count it: the player's position with every offset and
   * the reading lead added. Compare with a line's startMs and endMs.
   */
  t: number;
  /** Playback speed, so animations run at the song's pace. */
  rate: number;
  /** The next line to start, or -1. */
  next: number;
  /** The last line to have started (the one sung, or just sung), or -1. */
  last: number;
  /** Nothing to draw: no timed lyrics, or paused away from a line or for too long. */
  silent: boolean;
  /** A break long enough to show, in song time; `intro` before the first line. */
  pause: { fromMs: number; toMs: number; intro: boolean } | null;
}

/** The moment to draw: stripNow plus the song time, the next line and any break. */
export function lyricMoment(
  view: LyricsView,
  lines: readonly TimedLine[],
  sinceAnchorMs: number,
  pausedForMs: number,
): LyricMoment {
  const now = stripNow(view, lines, sinceAnchorMs, pausedForMs);
  const rate = view.playback.rate > 0 ? view.playback.rate : 1;
  const position = positionAt(view.playback, sinceAnchorMs);
  // Nothing to draw: no song with timed lyrics, or paused away from any line (or too long).
  const silent =
    !stripAllowed(view) ||
    lines.length === 0 ||
    position === null ||
    (view.playback.status === 'paused' && now.index < 0);
  if (silent) return { ...now, t: 0, rate, next: -1, last: -1, silent, pause: null };
  const t = position! + view.lyrics.offsetMs + LEAD_MS;
  const last = lastStarted(lines, t);
  const after = last + 1;
  const next = after < lines.length ? after : -1;
  let pause: LyricMoment['pause'] = null;
  if (now.index < 0 && next >= 0) {
    const fromMs = next > 0 ? lines[next - 1]!.endMs : 0;
    const toMs = lines[next]!.startMs;
    if (toMs - fromMs >= BREAK_MS) pause = { fromMs, toMs, intro: next === 0 };
  }
  return { ...now, t, rate, next, last, silent, pause };
}

/**
 * Where an animation that runs from `fromMs` to `toMs` in song time stands at song time
 * `t`, as CSS wants it: a duration and a (usually negative) delay, both in real ms.
 */
export function cssTiming(
  fromMs: number,
  toMs: number,
  t: number,
  rate: number,
): { durationMs: number; delayMs: number } {
  const r = rate > 0 ? rate : 1;
  return {
    durationMs: Math.max(1, Math.round((toMs - fromMs) / r)),
    delayMs: Math.round((fromMs - t) / r),
  };
}

/** One row of a design that shows several lines: a line, or the break before a line. */
export type LyricRow =
  | { kind: 'line'; index: number; state: 'past' | 'current' | 'next' }
  | { kind: 'break'; before: number };

/**
 * The `count` rows to show around the moment, with `before` rows of what was sung first
 * where there are that many. A long break gets a row of its own before the line it
 * leads to; in a short gap the line just sung stays the focus.
 */
export function rowsAround(
  lines: readonly TimedLine[],
  moment: LyricMoment,
  count: number,
  before: number,
): LyricRow[] {
  if (lines.length === 0 || count <= 0) return [];
  const items: LyricRow[] = [];
  const sung = moment.last;
  let focus = 0;
  for (let i = 0; i < lines.length; i++) {
    if (moment.pause && i === moment.next) {
      focus = items.length;
      items.push({ kind: 'break', before: i });
    }
    const state = i === moment.index ? 'current' : i <= sung ? 'past' : 'next';
    if (i === moment.index || (!moment.pause && moment.index < 0 && i === Math.max(0, sung))) {
      focus = items.length;
    }
    items.push({ kind: 'line', index: i, state });
  }
  const start = Math.max(0, Math.min(focus - before, items.length - count));
  return items.slice(start, start + count);
}

/** A BCP 47 tag from the characters of a line, for when Jarvis gave none. */
export function scriptLang(text: string): string {
  if (/[\p{Script=Hiragana}\p{Script=Katakana}]/u.test(text)) return 'ja';
  if (/\p{Script=Hangul}/u.test(text)) return 'ko';
  if (/\p{Script=Han}/u.test(text)) return 'zh';
  return '';
}

/**
 * Whether a song's words stand upright when written down a column, as Chinese,
 * Japanese and Korean do. Other scripts would lie on their side, so the vertical
 * design runs their lines across instead. Mostly-CJK songs keep their columns.
 */
export function readsDownwards(lines: readonly { text: string }[], title: string): boolean {
  let down = 0;
  let across = 0;
  for (const text of lines.length ? lines.map((l) => l.text) : [title]) {
    if (scriptLang(text)) down += 1;
    else if (/\p{L}/u.test(text)) across += 1;
  }
  return down >= across;
}

/** Songs without timed lyrics still show their title with a note, unless breaks show nothing. */
export const SONG_ONLY: ReadonlySet<LyricsStatus> = new Set([
  'none',
  'plain',
  'instrumental',
  'lookup_off',
  'offline',
  'no_timing',
]);

// ---------- the view, as the main process keeps it ----------

export const EMPTY_LYRICS: LyricsContent = {
  status: 'idle',
  lines: [],
  lang: '',
  offsetMs: 0,
  songOffsetMs: 0,
  provider: '',
  hasPlain: false,
  hidden: false,
  note: '',
  choices: [],
};

export const EMPTY_PLAYBACK: LyricsPlayback = {
  status: 'stopped',
  positionMs: 0,
  rate: 1,
  seq: 0,
};

export function initialLyricsView(connection: LyricsConnection = 'off'): LyricsView {
  return {
    connection,
    show: true,
    fullscreen: false,
    available: true,
    track: null,
    playback: EMPTY_PLAYBACK,
    anchorAt: 0,
    pausedAt: 0,
    lyrics: EMPTY_LYRICS,
  };
}

type Json = Record<string, unknown>;
const isObject = (v: unknown): v is Json =>
  typeof v === 'object' && v !== null && !Array.isArray(v);
const num = (v: unknown, fallback: number): number =>
  typeof v === 'number' && Number.isFinite(v) ? v : fallback;
const str = (v: unknown): string => (typeof v === 'string' ? v : '');
const bool = (v: unknown, fallback: boolean): boolean => (typeof v === 'boolean' ? v : fallback);

const PLAYBACK_STATUSES = new Set(['playing', 'paused', 'stopped', 'unknown']);
const LYRICS_STATUSES = new Set([
  'idle',
  'loading',
  'synced',
  'plain',
  'none',
  'instrumental',
  'no_timing',
  'not_song',
  'lookup_off',
  'hidden',
  'offline',
]);

function readTrack(v: unknown): LyricsTrack | null {
  if (!isObject(v) || !str(v['key'])) return null;
  return {
    key: str(v['key']),
    title: str(v['title']),
    artist: str(v['artist']),
    durationMs: typeof v['durationMs'] === 'number' ? v['durationMs'] : null,
    player: str(v['player']),
    source: str(v['source']),
    album: str(v['album']),
    cover: str(v['cover']),
    site: str(v['site']),
  };
}

function readPlayback(v: Json): LyricsPlayback {
  const status = str(v['status']);
  return {
    status: (PLAYBACK_STATUSES.has(status) ? status : 'unknown') as LyricsPlayback['status'],
    positionMs: num(v['positionMs'], 0),
    rate: num(v['rate'], 1),
    seq: num(v['seq'], 0),
  };
}

function readLyrics(v: Json): LyricsContent {
  const status = str(v['status']);
  const lines = Array.isArray(v['lines']) ? v['lines'] : [];
  return {
    status: (LYRICS_STATUSES.has(status) ? status : 'none') as LyricsContent['status'],
    lines: lines.filter(isObject).map((l) => ({
      startMs: num(l['startMs'], NaN),
      endMs: typeof l['endMs'] === 'number' ? l['endMs'] : null,
      text: str(l['text']),
    })),
    lang: str(v['lang']),
    offsetMs: num(v['offsetMs'], 0),
    songOffsetMs: num(v['songOffsetMs'], 0),
    provider: str(v['provider']),
    hasPlain: bool(v['hasPlain'], false),
    hidden: bool(v['hidden'], false),
    note: str(v['note']),
    choices: (Array.isArray(v['choices']) ? v['choices'] : [])
      .filter(isObject)
      .filter((c) => str(c['ref']))
      .map((c) => ({
        ref: str(c['ref']),
        title: str(c['title']),
        artist: str(c['artist']),
        durationMs: typeof c['durationMs'] === 'number' ? c['durationMs'] : null,
        lang: str(c['lang']),
        timed: bool(c['timed'], false),
        note: str(c['note']),
        shown: bool(c['shown'], false),
      })),
  };
}

/** Keeps the pause start while a song stays paused, so a heartbeat does not restart it. */
function pausedSince(view: LyricsView, playback: LyricsPlayback, sameSong: boolean, now: number) {
  if (playback.status !== 'paused') return 0;
  return sameSong && view.playback.status === 'paused' && view.pausedAt ? view.pausedAt : now;
}

/**
 * The view after one message from the stream. Unknown message types and
 * fields are ignored, so a newer Jarvis can add to the protocol.
 */
export function applyLyricsMessage(view: LyricsView, message: unknown, now: number): LyricsView {
  if (!isObject(message)) return view;
  switch (message['type']) {
    case 'snapshot': {
      if (num(message['v'], 0) < 1) return view;
      const track = readTrack(message['track']);
      const playback = isObject(message['playback'])
        ? readPlayback(message['playback'])
        : EMPTY_PLAYBACK;
      const sameSong = track !== null && track.key === view.track?.key;
      return {
        ...view,
        connection: 'live',
        show: bool(message['show'], view.show),
        fullscreen: bool(message['fullscreen'], false),
        available: bool(message['available'], true),
        track,
        playback,
        anchorAt: now,
        pausedAt: pausedSince(view, playback, sameSong, now),
        lyrics: isObject(message['lyrics']) ? readLyrics(message['lyrics']) : EMPTY_LYRICS,
      };
    }
    case 'playback': {
      const playback = readPlayback(message);
      return {
        ...view,
        playback,
        anchorAt: now,
        pausedAt: pausedSince(view, playback, true, now),
      };
    }
    case 'lyrics':
      return { ...view, lyrics: readLyrics(message) };
    case 'track': {
      // The same song with news, such as its cover art arriving after it started.
      const track = readTrack(message['track']);
      return track && track.key === view.track?.key ? { ...view, track } : view;
    }
    case 'display':
      return {
        ...view,
        show: bool(message['show'], view.show),
        fullscreen: bool(message['fullscreen'], view.fullscreen),
        available: bool(message['available'], view.available),
      };
    default:
      return view;
  }
}

export function withConnection(view: LyricsView, connection: LyricsConnection): LyricsView {
  return view.connection === connection ? view : { ...view, connection };
}

/** The song as her menu names it: "Title · Artist". */
export function songName(track: LyricsTrack): string {
  return track.artist ? `${track.title} · ${track.artist}` : track.title;
}

const languageNames = new Intl.DisplayNames(['en'], { type: 'language', fallback: 'none' });

function languageName(code: string): string {
  try {
    return (code && languageNames.of(code)) || '';
  } catch {
    return ''; // not a language code
  }
}

/** A set of lyrics as the menu names it: "Title · Artist · 3:34 · Korean, words only". */
export function choiceName(choice: LyricsChoice): string {
  const total = Math.round((choice.durationMs ?? 0) / 1000);
  const length = total ? `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}` : '';
  const remarks = [
    [languageName(choice.lang), choice.note === 'romanised' ? 'romanised' : '']
      .filter(Boolean)
      .join(', '),
    choice.timed ? '' : 'words only',
  ].filter(Boolean);
  return [choice.title, choice.artist, length, ...remarks].filter(Boolean).join(' · ');
}

/**
 * The first, greyed out line of her Lyrics menu: what the strip is doing, or
 * why it shows nothing.
 */
export function lyricsStatusText(view: LyricsView): string {
  switch (view.connection) {
    case 'remote':
      return 'Lyrics only work with Jarvis on this PC';
    case 'update':
      return 'Update Jarvis to show lyrics';
    case 'auth':
      return 'Lyrics need the Jarvis API key (Settings)';
    case 'off':
    case 'offline':
      return 'Lyrics need Jarvis running';
    default:
      break;
  }
  if (!view.show) return 'Lyrics are off';
  if (!view.available) return 'Windows is not saying what is playing';
  if (!view.track) return 'Nothing playing';
  if (view.fullscreen) return 'Hidden while an app is full screen';
  switch (view.lyrics.status) {
    case 'loading':
      return 'Looking up lyrics...';
    case 'synced':
      return view.playback.status === 'unknown'
        ? 'This player does not report where it is in the song'
        : songName(view.track) + (view.lyrics.note === 'romanised' ? ' (romanised)' : '');
    case 'plain':
      return view.lyrics.note === 'other_recording'
        ? 'Words found, but timed for another recording'
        : 'Words found, but no timing';
    case 'none':
      return view.lyrics.choices.some((c) => c.note === 'unsure')
        ? 'Not sure which lyrics are right'
        : 'No lyrics found for this song';
    case 'instrumental':
      return 'Instrumental';
    case 'no_timing':
      return 'This player does not report where it is in the song';
    case 'not_song':
      return 'Not a song';
    case 'lookup_off':
      return 'Online lookup is off';
    case 'hidden':
      return 'Hidden for this song';
    case 'offline':
      return 'Offline, lyrics will be looked up later';
    default:
      return 'Nothing playing';
  }
}

/** "0.5 s", "1.5 s": seconds as her replies say them. */
export function secondsText(ms: number): string {
  return `${Math.round(Math.abs(ms) / 100) / 10} s`;
}

/** Her one-line reply after the song's timing moved, e.g. "Lyrics 0.5 s earlier for this song." */
export function offsetReply(songOffsetMs: number): string {
  if (songOffsetMs === 0) return 'Lyrics timing reset for this song.';
  const way = songOffsetMs > 0 ? 'earlier' : 'later';
  return `Lyrics ${secondsText(songOffsetMs)} ${way} for this song.`;
}

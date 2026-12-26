/**
 * How lyrics look on screen: the design, where it sits, how solid it is and
 * what it says about the song. Saved with the buddy's settings and checked
 * whole on every load and change (cleanLook), so a hand-edited or older
 * settings file can never break the display.
 */
import type { Box } from './placement';
import type { LyricsTrack, SongDetails } from './types';

export type LyricsDesign = 'island' | 'captions' | 'stack' | 'bubble' | 'columns';
export type IslandPlace = 'top' | 'top-right' | 'clock' | 'her';
export type CaptionsPlace = 'bottom' | 'top';
export type LyricsTheme = 'dark' | 'light' | 'glass' | 'candy' | 'pixel';
export type LyricsBackdrop = 'solid' | 'translucent' | 'none' | 'custom';
export type LyricsHighlight = 'auto' | 'cyan' | 'pink' | 'gold';
export type LyricsBreaks = 'melody' | 'dots' | 'none';
export type LyricsFill = 'words' | 'smooth';
export type LinkService = 'auto' | 'ytmusic' | 'spotify' | 'apple' | 'youtube';
export type LyricsScreen = 'her' | 'main' | 'monitor';
/** The designs that show more than one line, each with its own count. */
export type MultiLineDesign = Exclude<LyricsDesign, 'island'>;

/** What the song card shows besides the title. */
export interface LyricsCardFields {
  cover: boolean;
  artist: boolean;
  album: boolean;
  year: boolean;
  player: boolean;
  source: boolean;
}

export interface LyricsLook {
  design: LyricsDesign;
  islandPlace: IslandPlace;
  captionsPlace: CaptionsPlace;
  lines: Record<MultiLineDesign, number>;
  theme: LyricsTheme;
  backdrop: LyricsBackdrop;
  /** Custom backdrop only: the background's and the text's opacity, in percent. */
  background: number;
  text: number;
  /** Text size in percent. */
  size: number;
  /** The lyrics turn clear around the pointer, so what is under them shows. */
  peek: boolean;
  highlight: LyricsHighlight;
  breaks: LyricsBreaks;
  /** Captions light up word by word, or in one smooth sweep. */
  fill: LyricsFill;
  /** The song's title shows with the lyrics (the card always has it). */
  title: boolean;
  card: LyricsCardFields;
  /** The title, artist and album in the card open the song in a music service. */
  links: boolean;
  linkService: LinkService;
  /** The card opens when the pointer rests on the song's picture, not on a click. */
  cardOnHover: boolean;
  /** Which screen lyrics placed on the screen use: hers, the main one or `monitor`. */
  screen: LyricsScreen;
  /** The monitor picked by hand, kept while it is unplugged; see shared/screens.ts. */
  monitor: { id: number; name: string } | null;
}

export const LINE_RANGE: Record<MultiLineDesign, [number, number]> = {
  stack: [2, 5],
  bubble: [1, 2],
  captions: [1, 2],
  columns: [2, 5],
};

export const SIZE_RANGE: [number, number] = [80, 200];
export const BACKGROUND_RANGE: [number, number] = [0, 100];
/** Text is never fainter than this, or it stops being readable. */
export const TEXT_RANGE: [number, number] = [40, 100];

export const DEFAULT_LOOK: LyricsLook = {
  design: 'island',
  islandPlace: 'top',
  captionsPlace: 'bottom',
  lines: { stack: 3, bubble: 2, captions: 2, columns: 3 },
  theme: 'dark',
  backdrop: 'solid',
  background: 60,
  text: 100,
  size: 100,
  peek: true,
  highlight: 'auto',
  breaks: 'melody',
  fill: 'words',
  title: true,
  card: { cover: true, artist: true, album: false, year: false, player: false, source: false },
  links: true,
  linkService: 'auto',
  cardOnHover: false,
  screen: 'her',
  monitor: null,
};

const DESIGNS: readonly LyricsDesign[] = ['island', 'captions', 'stack', 'bubble', 'columns'];
const ISLAND_PLACES: readonly IslandPlace[] = ['top', 'top-right', 'clock', 'her'];
const CAPTIONS_PLACES: readonly CaptionsPlace[] = ['bottom', 'top'];
const THEMES: readonly LyricsTheme[] = ['dark', 'light', 'glass', 'candy', 'pixel'];
const BACKDROPS: readonly LyricsBackdrop[] = ['solid', 'translucent', 'none', 'custom'];
const HIGHLIGHTS: readonly LyricsHighlight[] = ['auto', 'cyan', 'pink', 'gold'];
const BREAKS: readonly LyricsBreaks[] = ['melody', 'dots', 'none'];
const FILLS: readonly LyricsFill[] = ['words', 'smooth'];
const SERVICES: readonly LinkService[] = ['auto', 'ytmusic', 'spotify', 'apple', 'youtube'];
const SCREENS: readonly LyricsScreen[] = ['her', 'main', 'monitor'];

type Json = Record<string, unknown>;
const isObject = (v: unknown): v is Json =>
  typeof v === 'object' && v !== null && !Array.isArray(v);
const oneOf = <T extends string>(v: unknown, list: readonly T[], fallback: T): T =>
  list.includes(v as T) ? (v as T) : fallback;
const bool = (v: unknown, fallback: boolean): boolean => (typeof v === 'boolean' ? v : fallback);
const within = (v: unknown, [lo, hi]: [number, number], fallback: number): number =>
  typeof v === 'number' && Number.isFinite(v)
    ? Math.round(Math.max(lo, Math.min(hi, v)))
    : fallback;

/** A saved look made whole: unknown values fall back to the defaults, numbers to their range. */
export function cleanLook(saved: unknown): LyricsLook {
  const v = isObject(saved) ? saved : {};
  const d = DEFAULT_LOOK;
  const lines = isObject(v['lines']) ? v['lines'] : {};
  const card = isObject(v['card']) ? v['card'] : {};
  const { id, name } = isObject(v['monitor']) ? v['monitor'] : {};
  const monitor =
    Number.isFinite(id) && typeof name === 'string' ? { id: id as number, name } : null;
  const screen = oneOf(v['screen'], SCREENS, d.screen);
  return {
    design: oneOf(v['design'], DESIGNS, d.design),
    islandPlace: oneOf(v['islandPlace'], ISLAND_PLACES, d.islandPlace),
    captionsPlace: oneOf(v['captionsPlace'], CAPTIONS_PLACES, d.captionsPlace),
    lines: {
      stack: within(lines['stack'], LINE_RANGE.stack, d.lines.stack),
      bubble: within(lines['bubble'], LINE_RANGE.bubble, d.lines.bubble),
      captions: within(lines['captions'], LINE_RANGE.captions, d.lines.captions),
      columns: within(lines['columns'], LINE_RANGE.columns, d.lines.columns),
    },
    theme: oneOf(v['theme'], THEMES, d.theme),
    backdrop: oneOf(v['backdrop'], BACKDROPS, d.backdrop),
    background: within(v['background'], BACKGROUND_RANGE, d.background),
    text: within(v['text'], TEXT_RANGE, d.text),
    size: within(v['size'], SIZE_RANGE, d.size),
    peek: bool(v['peek'], d.peek),
    highlight: oneOf(v['highlight'], HIGHLIGHTS, d.highlight),
    breaks: oneOf(v['breaks'], BREAKS, d.breaks),
    fill: oneOf(v['fill'], FILLS, d.fill),
    title: bool(v['title'], d.title),
    card: {
      cover: bool(card['cover'], d.card.cover),
      artist: bool(card['artist'], d.card.artist),
      album: bool(card['album'], d.card.album),
      year: bool(card['year'], d.card.year),
      player: bool(card['player'], d.card.player),
      source: bool(card['source'], d.card.source),
    },
    links: bool(v['links'], d.links),
    linkService: oneOf(v['linkService'], SERVICES, d.linkService),
    cardOnHover: bool(v['cardOnHover'], d.cardOnHover),
    screen: screen === 'monitor' && !monitor ? d.screen : screen,
    monitor,
  };
}

/** How solid the background and the text are, from 0 to 1. */
export function lookAlpha(look: LyricsLook): { background: number; text: number } {
  switch (look.backdrop) {
    case 'solid':
      return { background: 0.94, text: 1 };
    case 'translucent':
      return { background: 0.6, text: 1 };
    case 'none':
      return { background: 0, text: 1 };
    default:
      return { background: look.background / 100, text: look.text / 100 };
  }
}

/** Lines shown at once; the island always shows one. */
export function linesShown(look: LyricsLook): number {
  return look.design === 'island' ? 1 : look.lines[look.design];
}

/** Whether lyrics sit on the screen (their own window) or beside her (in her window). */
export function placedOnScreen(look: LyricsLook): boolean {
  return look.design === 'captions' || (look.design === 'island' && look.islandPlace !== 'her');
}

/** Which corner or edge of the screen window the lyrics hug. */
export type ScreenSpot = 'top' | 'top-right' | 'bottom-right' | 'bottom';

export function screenSpot(look: LyricsLook): ScreenSpot | null {
  if (look.design === 'captions') return look.captionsPlace === 'top' ? 'top' : 'bottom';
  if (look.design !== 'island') return null;
  switch (look.islandPlace) {
    case 'top':
      return 'top';
    case 'top-right':
      return 'top-right';
    case 'clock':
      return 'bottom-right';
    default:
      return null;
  }
}

/** Room for the open song card, which the lyrics window keeps beside the lyrics. */
const CARD_ROOM = 250;

/**
 * The lyrics window on a screen's work area: big enough for the lyrics at their
 * size and the open card, against the edge or corner the look asks for. It is
 * clear and lets clicks through everywhere the lyrics are not.
 */
export function screenBounds(look: LyricsLook, area: Box): Box | null {
  const spot = screenSpot(look);
  if (!spot) return null;
  const s = look.size / 100;
  const captions = look.design === 'captions';
  const wanted = captions ? Math.max(720, Math.round(area.width * 0.8)) : Math.round(460 * s + 140);
  const width = Math.min(area.width, captions ? Math.min(wanted, 1400) : Math.max(560, wanted));
  const lyrics = captions
    ? Math.round((40 + 80 * s) * (look.lines.captions + 1))
    : Math.round(80 * s + 30);
  const height = Math.min(area.height, lyrics + CARD_ROOM);
  const right = area.x + area.width - width;
  const bottom = area.y + area.height - height;
  const centre = area.x + Math.round((area.width - width) / 2);
  switch (spot) {
    case 'top':
      return { x: centre, y: area.y, width, height };
    case 'top-right':
      return { x: right, y: area.y, width, height };
    case 'bottom-right':
      return { x: right, y: bottom, width, height };
    default:
      return { x: centre, y: bottom, width, height };
  }
}

// ---------- song links ----------

export type Service = Exclude<LinkService, 'auto'>;

export const SERVICE_NAMES: Record<Service, string> = {
  ytmusic: 'YouTube Music',
  spotify: 'Spotify',
  apple: 'Apple Music',
  youtube: 'YouTube',
};

/** The service links open in: the one chosen, else the one playing the song, else YouTube Music. */
export function linkServiceFor(look: LyricsLook, track: LyricsTrack): Service {
  if (look.linkService !== 'auto') return look.linkService;
  const player = track.player.toLowerCase();
  if (player.includes('spotify')) return 'spotify';
  if (player.includes('apple music') || player.includes('itunes')) return 'apple';
  if (track.site === 'youtube') return 'youtube';
  return 'ytmusic';
}

export type LinkKind = 'song' | 'artist' | 'album';

const q = (text: string) => encodeURIComponent(text.trim().replace(/\s+/g, ' '));

/**
 * Where a click on the song, its artist or its album goes. YouTube Music opens
 * the song's or album's own page when Jarvis found it, every other service a
 * search for it. Null when there is nothing to search for.
 */
export function songLink(
  service: Service,
  kind: LinkKind,
  track: LyricsTrack,
  details: SongDetails | null,
): string | null {
  const known = details && details.key === track.key ? details : null;
  const album = known?.album || track.album;
  const terms =
    kind === 'artist'
      ? track.artist
      : kind === 'album'
        ? [album, track.artist].filter(Boolean).join(' ')
        : [track.title, track.artist].filter(Boolean).join(' ');
  if (!terms.trim() || (kind === 'album' && !album)) return null;
  if (service === 'ytmusic') {
    if (kind === 'song' && known?.videoId) {
      return `https://music.youtube.com/watch?v=${encodeURIComponent(known.videoId)}`;
    }
    if (kind === 'album' && known?.albumId) {
      return `https://music.youtube.com/browse/${encodeURIComponent(known.albumId)}`;
    }
    return `https://music.youtube.com/search?q=${q(terms)}`;
  }
  if (service === 'spotify') return `https://open.spotify.com/search/${q(terms)}`;
  if (service === 'apple') return `https://music.apple.com/search?term=${q(terms)}`;
  return `https://www.youtube.com/results?search_query=${q(terms)}`;
}

const LINK_HOSTS = new Set([
  'music.youtube.com',
  'open.spotify.com',
  'music.apple.com',
  'www.youtube.com',
]);

/** Only links the song card makes may leave the buddy for the browser. */
export function isSongLink(url: string): boolean {
  try {
    const u = new URL(url);
    return u.protocol === 'https:' && LINK_HOSTS.has(u.hostname) && !u.username && !u.password;
  } catch {
    return false;
  }
}

/** The player as the card names it, e.g. "Firefox · YouTube Music". */
export function playerText(track: LyricsTrack): string {
  const site =
    track.site === 'youtube_music'
      ? 'YouTube Music'
      : track.site === 'youtube'
        ? 'YouTube'
        : track.site === 'bilibili'
          ? 'bilibili'
          : '';
  return [track.player, site].filter(Boolean).join(' · ');
}

/** Where the lyrics came from, as the card credits it. */
export function sourceText(provider: string): string {
  switch (provider) {
    case 'lrclib':
      return 'Lyrics from LRCLIB';
    case 'ytmusic':
      return 'Lyrics from YouTube Music';
    case 'local':
      return 'Lyrics from your lyrics folder';
    default:
      return '';
  }
}

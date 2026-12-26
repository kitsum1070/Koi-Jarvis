/**
 * Types shared between the main process, the preload bridge and the renderer.
 */
import { DEFAULT_LOOK, type LyricsLook } from './lyricsLook';
import { DEFAULT_TRANSLATE_TO } from './translate';

/** `jarvis` is the default brain; the others are fallbacks that talk to a model directly. */
export type ProviderId = 'jarvis' | 'ollama' | 'gemini' | 'claude';

/** What the buddy is doing right now; the renderer maps this to a sprite. */
export type BuddyMood = 'idle' | 'thinking' | 'working' | 'happy' | 'love' | 'sad';

/** Bumped when a saved setting needs a one-off change on upgrade. */
export const SETTINGS_VERSION = 3;

export interface Settings {
  settingsVersion: number;
  provider: ProviderId;
  /** Model id per provider. Empty for Jarvis means "the model Jarvis is serving". */
  models: Record<ProviderId, string>;
  /** Where the Jarvis server listens, e.g. `http://127.0.0.1:8000`. */
  jarvisUrl: string;
  ollamaUrl: string;
  /** Email used to sign in to the start page. */
  startpageEmail: string;
  defaultMusicQuery: string;
  musicVolume: number;
  theme: 'light' | 'dark';
  /** Sprite scale: the 32px face is drawn at 32 × spriteScale CSS pixels. */
  spriteScale: number;
  /** Where she was last put: the point under the middle of her feet. Null puts her bottom right. */
  position: { x: number; y: number } | null;
  /** Where the settings window was last put: its top-left corner. Null opens it beside her. */
  settingsPosition: { x: number; y: number } | null;
  /** Language a double-clicked word or her reply is translated into, e.g. "zh-TW". */
  translateLanguage: string;
  /** How lyrics look on screen (see shared/lyricsLook.ts). */
  lyricsLook: LyricsLook;
}

export const MIN_SPRITE_SCALE = 1.5;
export const MAX_SPRITE_SCALE = 8;
export const DEFAULT_SPRITE_SCALE = 4;
/** The settings slider moves in quarter steps; Ctrl+scroll and the menu move one visible size. */
export const SPRITE_SCALE_STEP = 0.25;

export const SIZE_PRESETS: { label: string; scale: number }[] = [
  { label: 'Small', scale: 2 },
  { label: 'Medium', scale: 3 },
  { label: 'Large', scale: 4 },
  { label: 'Extra large', scale: 6 },
];

export function clampSpriteScale(scale: number): number {
  const n = Number.isFinite(scale) ? scale : DEFAULT_SPRITE_SCALE;
  const rounded = Math.round(n * 1000) / 1000;
  return Math.max(MIN_SPRITE_SCALE, Math.min(MAX_SPRITE_SCALE, rounded));
}

/**
 * The scale actually drawn: rounded so every sprite pixel covers a whole number
 * of screen pixels (on a 150% display, scale 3 becomes 3.33), which keeps the
 * pixel art crisp at any size and any Windows display scaling.
 */
export function crispScale(scale: number, devicePixelRatio: number): number {
  const dpr = devicePixelRatio > 0 ? devicePixelRatio : 1;
  return Math.max(1, Math.round(clampSpriteScale(scale) * dpr)) / dpr;
}

/**
 * One visible size bigger (steps > 0) or smaller: the next whole number of screen
 * pixels per sprite pixel, so every Ctrl+scroll notch changes what you see.
 */
export function stepScale(scale: number, steps: number, devicePixelRatio: number): number {
  const dpr = devicePixelRatio > 0 ? devicePixelRatio : 1;
  const now = Math.max(1, Math.round(clampSpriteScale(scale) * dpr));
  return clampSpriteScale(Math.max(1, now + Math.round(steps)) / dpr);
}

/**
 * Height above the face and message box kept for the speech bubble at least:
 * about nine lines of text. Where there is room the window is taller (see buddyHeight).
 */
export const BUBBLE_ROOM = 250;

/**
 * The buddy window grows with the sprite: room for the face, the message box, and a
 * speech bubble beside her face on either side (see shared/layout.ts), so it fits
 * there even when she stands in the middle of a screen.
 */
export function buddyWindowSize(scale: number): { width: number; height: number } {
  // A little above the face itself, for the snapped scale on scaled displays.
  const face = Math.ceil(32 * clampSpriteScale(scale)) + 8;
  // 16px more for a second row of lyrics under her (see FOOT_ROOM), so the room above stays.
  return { width: Math.max(520, face + 420), height: face + BUBBLE_ROOM + 16 };
}

export const DEFAULT_JARVIS_URL = 'http://127.0.0.1:8000';

export const DEFAULT_SETTINGS: Settings = {
  settingsVersion: SETTINGS_VERSION,
  provider: 'jarvis',
  models: {
    jarvis: '',
    ollama: 'qwen3:8b',
    gemini: 'gemini-2.5-flash',
    claude: 'claude-opus-5-5',
  },
  jarvisUrl: DEFAULT_JARVIS_URL,
  ollamaUrl: 'http://127.0.0.1:11434',
  startpageEmail: '',
  defaultMusicQuery: 'lofi hip hop beats to relax study to',
  musicVolume: 50,
  theme: 'light',
  spriteScale: DEFAULT_SPRITE_SCALE,
  position: null,
  settingsPosition: null,
  translateLanguage: DEFAULT_TRANSLATE_TO,
  lyricsLook: DEFAULT_LOOK,
};

/** Keys that can be stored encrypted on this PC. */
export type SecretName = 'jarvis' | 'gemini' | 'claude';

/** Which keys are stored (never the values). */
export type SecretStatus = Record<SecretName, boolean>;

export interface StartpageStatus {
  configured: boolean;
  signedIn: boolean;
  email: string | null;
}

// ---------- lyrics (see shared/lyrics.ts) ----------

/** Why the strip shows a line or stays empty, as Jarvis reports it for the playing song. */
export type LyricsStatus =
  | 'idle'
  | 'loading'
  | 'synced'
  | 'plain'
  | 'none'
  | 'instrumental'
  | 'no_timing'
  | 'not_song'
  | 'lookup_off'
  | 'hidden'
  | 'offline';

/** How the buddy is connected to Jarvis's lyrics stream. */
export type LyricsConnection =
  /** Not watching: she is hidden, or has not started watching yet. */
  | 'off'
  /** Jarvis is not answering at its address. */
  | 'offline'
  | 'live'
  /** Jarvis answers but has no lyrics routes: it is older than the buddy. */
  | 'update'
  /** Jarvis wants an API key the buddy does not have. */
  | 'auth'
  /** Jarvis is on another PC; it would read that PC's music, so lyrics stay off. */
  | 'remote';

export interface LyricLine {
  startMs: number;
  /** When the line stops showing; null leaves it to the next line or a default. */
  endMs: number | null;
  text: string;
}

export interface LyricsTrack {
  key: string;
  title: string;
  artist: string;
  durationMs: number | null;
  player: string;
  source: string;
  /** As the player names it; often empty for songs playing in a browser. */
  album: string;
  /** Names the player's cover art, and changes with it; empty while there is none. */
  cover: string;
  /** The site a browser plays it from: `youtube_music`, `youtube`, `browser`; empty for apps. */
  site: string;
}

/** What Jarvis can find out about a song beyond what the player says. */
export interface SongDetails {
  /** The song these belong to (LyricsTrack.key). */
  key: string;
  /** The album's year, e.g. "2019"; empty when unknown. */
  year: string;
  album: string;
  /** The song and its album on YouTube Music. */
  videoId: string;
  albumId: string;
}

export interface LyricsPlayback {
  /** `unknown` means the player's position cannot be trusted, so nothing shows. */
  status: 'playing' | 'paused' | 'stopped' | 'unknown';
  positionMs: number;
  rate: number;
  seq: number;
}

/** One set of lyrics Jarvis found for the song, to choose by hand. */
export interface LyricsChoice {
  ref: string;
  title: string;
  artist: string;
  durationMs: number | null;
  /** ISO 639 code of the words; empty when unknown. */
  lang: string;
  timed: boolean;
  note: string;
  /** These are the ones on screen. */
  shown: boolean;
}

export interface LyricsContent {
  status: LyricsStatus;
  lines: LyricLine[];
  /** BCP 47 tag for the lyrics' script, e.g. "ja" or "zh-Hant"; empty when unknown. */
  lang: string;
  /** Every offset added together, in ms; positive shows lines earlier. */
  offsetMs: number;
  /** This song's own share of offsetMs (the menu's Earlier and Later). */
  songOffsetMs: number;
  provider: string;
  hasPlain: boolean;
  hidden: boolean;
  /**
   * `romanised` when only words in Latin letters were found, `other_recording`
   * when the words are right but were timed for another version; else empty.
   */
  note: string;
  choices: LyricsChoice[];
}

/** Everything the buddy knows about the playing song, kept by the main process. */
export interface LyricsView {
  connection: LyricsConnection;
  /** Lyrics switched on (in Jarvis, so chat and every client share it). */
  show: boolean;
  /** An app is full screen and lyrics hide for it. */
  fullscreen: boolean;
  /** Windows reports what is playing. */
  available: boolean;
  track: LyricsTrack | null;
  playback: LyricsPlayback;
  /** Wall clock (ms) when the playback anchor arrived; the page turns it into its own clock. */
  anchorAt: number;
  /** Wall clock (ms) since when the song has been paused; 0 while it is not. */
  pausedAt: number;
  lyrics: LyricsContent;
}

/** The sample song shown in place of the real one, and the real song it covers. */
export interface LyricsPreviewState {
  on: boolean;
  /** Title of the song playing underneath; empty when nothing is playing. */
  song: string;
}

/** Lyrics settings, stored in Jarvis. */
export interface LyricsSettings {
  show: boolean;
  online: boolean;
  global_offset_ms: number;
  hide_fullscreen: boolean;
  /** Chinese lyrics as found, or converted to Traditional or Simplified characters. */
  chinese: 'as_found' | 'traditional' | 'simplified';
}

/** A reminder that has come due and waits in her bubble until it is dismissed. */
export interface WaitingReminder {
  /** Counts up in the order they came due. */
  id: number;
  text: string;
  /** "Due 16:30", or when it was due if Jarvis was closed then; may be empty. */
  note: string;
  /** Jarvis said which reminder this is, so it can be set again. */
  canSnooze: boolean;
  /** It says that several were missed. The dashboard lists them. */
  missed?: boolean;
  /** It is the morning summary, in words of its own. */
  summary?: boolean;
}

export interface ReplyEvent {
  text: string;
  /** A quieter line under the text. */
  note?: string;
  /** Set when the reply came from an error rather than the model. */
  error?: boolean;
  /** The user stopped the reply; `text` is what was written by then, if anything. */
  stopped?: boolean;
  /** Something she says about herself, with nothing in it to translate or copy. */
  notice?: boolean;
  /** With an error or a stop: the message reached Jarvis, or a tool ran, so sending it again could repeat it. */
  mayHaveActed?: boolean;
  /** Offers a button in the bubble; `start-jarvis` starts the Jarvis server. */
  action?: 'start-jarvis';
  /** Keeps the bubble up until it is replaced, instead of fading after a while. */
  sticky?: boolean;
}

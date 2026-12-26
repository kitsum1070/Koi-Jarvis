/** Koi's background music, which Jarvis finds on YouTube and plays without a window. */

/** Something on the user's own list: a search, or the link of a playlist, song or video. */
export interface SavedMusic {
  name: string;
  query: string;
  /** A picture's link, when one is known. */
  cover?: string;
}

export interface MusicSettings {
  volume: number;
  /** What "bg music" plays. Always one of `saved`. */
  defaultQuery: string;
  saved: SavedMusic[];
}

export interface MusicPatch extends Partial<MusicSettings> {
  /** The volume slider is still moving: it is heard at once, and saved when it rests. */
  moving?: boolean;
}

export interface MusicStatus extends MusicSettings {
  state: 'playing' | 'paused' | 'stopped';
  /** The track playing or paused, or the last one played; null before the first. */
  title: string | null;
  /** What led to the track, and its own link. */
  query: string;
  page: string;
  /** There are more matches for the search it came from, or it is from a playlist. */
  canSkip: boolean;
  /** The search being looked up right now, or empty. */
  finding: string;
  artist: string;
  cover: string;
  /** In seconds; null when unknown or live. */
  duration: number | null;
  /** How far into the track, in seconds. */
  position: number;
  live: boolean;
  shuffle: boolean;
  /** The playlist the track is from, and its place there. */
  playlist: { name: string; link: string; number: number; count: number } | null;
  /** The link of the song being previewed, or empty. */
  preview: string;
  /** Seconds left of the preview; null while it is looked up. */
  previewLeft: number | null;
}

/** A song on YouTube Music. */
export interface Song {
  title: string;
  artist: string;
  duration: number | null;
  page: string;
  cover: string;
}

/** A playlist found on YouTube Music. */
export interface PlaylistMatch {
  name: string;
  by: string;
  link: string;
  cover: string;
}

/** A song in one of the user's own playlists. */
export interface OwnSong extends Song {
  /** YouTube's name for this entry: a song can be in a playlist twice. */
  item: string;
  /** Its place, which also counts entries that no longer play. */
  position: number;
}

export interface Playlist {
  name: string;
  link: string;
  cover: string;
  tracks: (Song | OwnSong)[];
  /** The signed-in user can change it. */
  editable?: boolean;
}

/** A playlist of the signed-in user. */
export interface OwnPlaylist {
  name: string;
  link: string;
  cover: string;
  /** Null when YouTube does not say. */
  count: number | null;
  editable: boolean;
}

export interface YouTubeAccount {
  /** Jarvis has a Google project to sign in with. */
  configured: boolean;
  signedIn: boolean;
  /** The name of the YouTube channel. */
  name: string;
  /** Google's page is open in the browser. */
  waiting: boolean;
  problem: string;
  /** The number of the Google project, or empty. */
  project: string;
}

export type PlaylistChange =
  | { kind: 'add'; link: string; page: string; position?: number }
  | { kind: 'remove'; link: string; item: string }
  | { kind: 'move'; link: string; item: string; to: number };

export interface PlaylistRequest {
  link: string;
  /** The song to start from, counted from 0. */
  start?: number;
  /** Left as it was when not given. */
  shuffle?: boolean;
}

/** A match on YouTube. */
export interface MusicMatch {
  title: string;
  channel: string;
  /** In seconds; null when unknown or live. */
  duration: number | null;
  url: string;
  live: boolean;
}

/** What to play: a saved entry, or a match the user picked from a search. */
export interface MusicRequest {
  query: string;
  page?: string;
  index?: number;
}

/** "4:05" or "1:20:22". */
export function lengthText(seconds: number): string {
  const s = Math.round(seconds);
  const two = (n: number) => String(n).padStart(2, '0');
  const minutes = Math.floor(s / 60) % 60;
  const hours = Math.floor(s / 3600);
  return hours ? `${hours}:${two(minutes)}:${two(s % 60)}` : `${minutes}:${two(s % 60)}`;
}

/** "4 h 31 min" or "38 min". */
export function totalText(songs: Song[]): string {
  const minutes = Math.round(songs.reduce((sum, s) => sum + (s.duration ?? 0), 0) / 60);
  const hours = Math.floor(minutes / 60);
  return hours ? `${hours} h ${minutes % 60} min` : `${minutes} min`;
}

export function countText(songs: number): string {
  return `${songs} ${songs === 1 ? 'song' : 'songs'}`;
}

export type LinkKind = 'playlist' | 'song' | 'video' | 'search';

const VIDEO_ID = /^[\w-]{6,20}$/;

function youtubeUrl(text: string): URL | null {
  try {
    const url = new URL(text.trim());
    const known =
      /^https?:$/.test(url.protocol) && /(^|\.)(youtube\.com|youtu\.be)$/.test(url.host);
    return known ? url : null;
  } catch {
    return null;
  }
}

/** What a saved entry or typed text leads to. */
export function kindOf(text: string): LinkKind {
  const url = youtubeUrl(text);
  if (!url) return /^https?:\/\//i.test(text.trim()) ? 'video' : 'search';
  if (url.pathname === '/playlist' && url.searchParams.get('list')) return 'playlist';
  return url.host === 'music.youtube.com' ? 'song' : 'video';
}

function videoOf(link: string): string {
  const url = youtubeUrl(link);
  const id = url?.host.endsWith('youtu.be') ? url.pathname.slice(1) : url?.searchParams.get('v');
  return id && VIDEO_ID.test(id) ? id : '';
}

/** YouTube has a picture for each video, so a song without a cover can still show one. */
export function coverOf(page: string): string {
  const id = videoOf(page);
  return id && `https://i.ytimg.com/vi/${id}/mqdefault.jpg`;
}

/** Whether two links or searches are the same music: a song has a link on each YouTube site. */
export function sameMusic(a: string, b: string): boolean {
  return a === b || (videoOf(a) !== '' && videoOf(a) === videoOf(b));
}

/**
 * The entry on the list that the current track came from. A video kept from a
 * search counts before the search itself.
 */
export function savedNow(m: MusicStatus): SavedMusic | null {
  if (m.state === 'stopped') return null;
  return (
    m.saved.find((s) => sameMusic(s.query, m.page)) ??
    m.saved.find((s) => s.query === m.query) ??
    null
  );
}

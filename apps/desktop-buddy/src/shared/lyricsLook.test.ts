import { describe, expect, it } from 'vitest';
import {
  cleanLook,
  DEFAULT_LOOK,
  isSongLink,
  linesShown,
  linkServiceFor,
  lookAlpha,
  placedOnScreen,
  playerText,
  screenBounds,
  screenSpot,
  songLink,
  sourceText,
  type LyricsLook,
} from './lyricsLook';
import type { LyricsTrack, SongDetails } from './types';

const look = (patch: Partial<LyricsLook> = {}): LyricsLook => ({ ...DEFAULT_LOOK, ...patch });

const track = (patch: Partial<LyricsTrack> = {}): LyricsTrack => ({
  key: 'k1',
  title: 'Paper Lanterns',
  artist: 'Night Fixtures',
  durationMs: 200_000,
  player: 'Firefox',
  source: 'windows',
  album: '',
  cover: '',
  site: 'youtube_music',
  ...patch,
});

const AREA = { x: 0, y: 0, width: 1920, height: 1032 };

describe('cleanLook', () => {
  it('starts from the island at the top of her screen', () => {
    expect(cleanLook(undefined)).toEqual(DEFAULT_LOOK);
    expect(DEFAULT_LOOK.design).toBe('island');
    expect(DEFAULT_LOOK.islandPlace).toBe('top');
    expect(DEFAULT_LOOK.screen).toBe('her');
  });

  it('keeps what is valid and drops the rest', () => {
    const clean = cleanLook({
      design: 'stack',
      theme: 'neon',
      lines: { stack: 9, bubble: 0, captions: '2' },
      size: 500,
      background: -4,
      text: 12.6,
      card: { year: true, cover: 'yes' },
      links: 'no',
    });
    expect(clean.design).toBe('stack');
    expect(clean.theme).toBe(DEFAULT_LOOK.theme);
    expect(clean.lines).toEqual({ stack: 5, bubble: 1, captions: 2, columns: 3 });
    expect(clean.size).toBe(200);
    expect(clean.background).toBe(0);
    // Text never fades below 40%, or the lyrics could vanish.
    expect(clean.text).toBe(40);
    expect(clean.card.year).toBe(true);
    expect(clean.card.cover).toBe(DEFAULT_LOOK.card.cover);
    expect(clean.links).toBe(DEFAULT_LOOK.links);
  });

  it('survives anything saved in its place', () => {
    for (const saved of [null, 3, 'island', [], { lines: [], card: null }]) {
      expect(() => cleanLook(saved)).not.toThrow();
    }
  });
});

describe('look helpers', () => {
  it('turns the background setting into opacities', () => {
    expect(lookAlpha(look({ backdrop: 'solid' }))).toEqual({ background: 0.94, text: 1 });
    expect(lookAlpha(look({ backdrop: 'none' })).background).toBe(0);
    expect(lookAlpha(look({ backdrop: 'custom', background: 35, text: 70 }))).toEqual({
      background: 0.35,
      text: 0.7,
    });
    // The sliders only count with the custom background.
    expect(lookAlpha(look({ backdrop: 'solid', background: 10, text: 40 })).text).toBe(1);
  });

  it('keeps a picked monitor, and falls back to her screen without one', () => {
    const monitor = { id: 7, name: 'VA249' };
    expect(cleanLook({ screen: 'monitor', monitor })).toMatchObject({ screen: 'monitor', monitor });
    for (const bad of [undefined, 'VA249', { id: '7', name: 'VA249' }, { id: 7 }]) {
      expect(cleanLook({ screen: 'monitor', monitor: bad })).toMatchObject({
        screen: 'her',
        monitor: null,
      });
    }
  });

  it('knows which designs go on the screen and which beside her', () => {
    expect(placedOnScreen(look())).toBe(true);
    expect(placedOnScreen(look({ islandPlace: 'her' }))).toBe(false);
    expect(placedOnScreen(look({ design: 'captions' }))).toBe(true);
    for (const design of ['stack', 'bubble', 'columns'] as const) {
      expect(placedOnScreen(look({ design }))).toBe(false);
      expect(screenSpot(look({ design }))).toBeNull();
    }
    expect(screenSpot(look({ islandPlace: 'clock' }))).toBe('bottom-right');
    expect(screenSpot(look({ design: 'captions', captionsPlace: 'top' }))).toBe('top');
  });

  it('counts the lines each design shows', () => {
    expect(linesShown(look())).toBe(1);
    expect(linesShown(look({ design: 'stack' }))).toBe(DEFAULT_LOOK.lines.stack);
  });
});

describe('screenBounds', () => {
  it('puts the island at the top middle, with room for the card under it', () => {
    const b = screenBounds(look(), AREA)!;
    expect(b.y).toBe(0);
    expect(b.x + b.width / 2).toBeCloseTo(960, 0);
    expect(b.height).toBeGreaterThan(250);
  });

  it('puts the island by the clock in the bottom right corner of the work area', () => {
    const b = screenBounds(look({ islandPlace: 'clock' }), AREA)!;
    expect(b.x + b.width).toBe(1920);
    expect(b.y + b.height).toBe(1032);
  });

  it('gives captions most of the screen width, within limits', () => {
    const b = screenBounds(look({ design: 'captions' }), AREA)!;
    expect(b.width).toBe(1400);
    expect(b.y + b.height).toBe(1032);
    const small = screenBounds(look({ design: 'captions' }), { ...AREA, width: 800 })!;
    expect(small.width).toBe(720);
  });

  it('grows with the text size and never leaves the work area', () => {
    const big = screenBounds(look({ size: 200 }), AREA)!;
    expect(big.width).toBeGreaterThan(screenBounds(look(), AREA)!.width);
    const tiny = screenBounds(look({ size: 200 }), { x: 100, y: 50, width: 400, height: 300 })!;
    expect(tiny.x).toBeGreaterThanOrEqual(100);
    expect(tiny.width).toBeLessThanOrEqual(400);
    expect(tiny.height).toBeLessThanOrEqual(300);
  });

  it('has no window for designs beside her', () => {
    expect(screenBounds(look({ design: 'bubble' }), AREA)).toBeNull();
  });
});

describe('song links', () => {
  const details: SongDetails = {
    key: 'k1',
    year: '2021',
    album: 'Harbour Lights',
    videoId: 'abc_123',
    albumId: 'MPREb_x',
  };

  it('follow the app playing the song unless one is chosen', () => {
    expect(linkServiceFor(look(), track())).toBe('ytmusic');
    expect(linkServiceFor(look(), track({ player: 'Spotify', site: '' }))).toBe('spotify');
    expect(linkServiceFor(look(), track({ player: 'Apple Music', site: '' }))).toBe('apple');
    expect(linkServiceFor(look(), track({ site: 'youtube' }))).toBe('youtube');
    expect(linkServiceFor(look({ linkService: 'spotify' }), track())).toBe('spotify');
  });

  it('open the exact YouTube Music page once it is known', () => {
    expect(songLink('ytmusic', 'song', track(), details)).toBe(
      'https://music.youtube.com/watch?v=abc_123',
    );
    expect(songLink('ytmusic', 'album', track(), details)).toBe(
      'https://music.youtube.com/browse/MPREb_x',
    );
    expect(songLink('ytmusic', 'song', track(), null)).toBe(
      'https://music.youtube.com/search?q=Paper%20Lanterns%20Night%20Fixtures',
    );
  });

  it('ignore details found for another song', () => {
    const other = { ...details, key: 'k2' };
    expect(songLink('ytmusic', 'song', track(), other)).toContain('/search?q=');
    expect(songLink('ytmusic', 'album', track(), other)).toBeNull();
  });

  it('search the other services', () => {
    expect(songLink('spotify', 'artist', track(), null)).toBe(
      'https://open.spotify.com/search/Night%20Fixtures',
    );
    expect(songLink('apple', 'song', track(), null)).toBe(
      'https://music.apple.com/search?term=Paper%20Lanterns%20Night%20Fixtures',
    );
    expect(songLink('youtube', 'song', track(), null)).toMatch(
      /^https:\/\/www\.youtube\.com\/results\?search_query=/,
    );
    expect(songLink('spotify', 'artist', track({ artist: '' }), null)).toBeNull();
  });

  it('escape what they search for', () => {
    const url = songLink('ytmusic', 'song', track({ title: 'A&B?c=d #1' }), null)!;
    expect(new URL(url).searchParams.get('q')).toBe('A&B?c=d #1 Night Fixtures');
  });

  it('only let music service pages out', () => {
    expect(isSongLink('https://music.youtube.com/watch?v=x')).toBe(true);
    expect(isSongLink('https://open.spotify.com/search/x')).toBe(true);
    expect(isSongLink('http://music.youtube.com/watch?v=x')).toBe(false);
    expect(isSongLink('https://evil.example/music.youtube.com')).toBe(false);
    expect(isSongLink('https://user:pw@music.youtube.com/')).toBe(false);
    expect(isSongLink('file:///C:/Windows/notepad.exe')).toBe(false);
    expect(isSongLink('javascript:alert(1)')).toBe(false);
    expect(isSongLink('not a url')).toBe(false);
  });
});

describe('card text', () => {
  it('names the player and the site', () => {
    expect(playerText(track())).toBe('Firefox · YouTube Music');
    expect(playerText(track({ player: 'Spotify', site: '' }))).toBe('Spotify');
  });

  it('credits where the lyrics came from', () => {
    expect(sourceText('lrclib')).toBe('Lyrics from LRCLIB');
    expect(sourceText('preview')).toBe('');
  });
});

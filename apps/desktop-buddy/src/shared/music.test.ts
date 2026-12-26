import { describe, expect, it } from 'vitest';
import {
  countText,
  coverOf,
  kindOf,
  lengthText,
  sameMusic,
  savedNow,
  totalText,
  type MusicStatus,
} from './music';

const status = (patch: Partial<MusicStatus>): MusicStatus => ({
  state: 'playing',
  title: 'A song',
  query: 'jazz',
  page: 'https://y/1',
  canSkip: true,
  finding: '',
  artist: '',
  cover: '',
  duration: null,
  position: 0,
  live: false,
  shuffle: false,
  playlist: null,
  preview: '',
  previewLeft: null,
  volume: 30,
  defaultQuery: 'jazz',
  saved: [
    { name: 'Jazz', query: 'jazz' },
    { name: 'A song', query: 'https://y/1' },
  ],
  ...patch,
});

describe('lengthText', () => {
  it('shows hours only when there are any', () => {
    expect([5, 245, 4822, 36000].map(lengthText)).toEqual(['0:05', '4:05', '1:20:22', '10:00:00']);
  });
});

describe('links', () => {
  it('tells a playlist, song, video and search apart', () => {
    const texts = [
      'https://music.youtube.com/playlist?list=PL1',
      'https://www.youtube.com/playlist?list=PL1',
      'https://music.youtube.com/watch?v=abcdefghijk',
      'https://youtu.be/abcdefghijk',
      'https://example.com/playlist?list=PL1',
      'rainy jazz',
    ];
    expect(texts.map(kindOf)).toEqual(['playlist', 'playlist', 'song', 'video', 'video', 'search']);
  });

  it('finds the picture of a video and of nothing else', () => {
    const picture = 'https://i.ytimg.com/vi/abcdefghijk/mqdefault.jpg';
    expect(coverOf('https://music.youtube.com/watch?v=abcdefghijk')).toBe(picture);
    expect(coverOf('https://youtu.be/abcdefghijk')).toBe(picture);
    for (const other of [
      'rain',
      'https://youtube.com/watch?v=../../x',
      'https://a.b/watch?v=abcdefghijk',
    ])
      expect(coverOf(other)).toBe('');
  });
});

describe('sameMusic', () => {
  it('knows a song by either of its links', () => {
    const song = 'https://music.youtube.com/watch?v=abcdefghijk';
    expect(sameMusic(song, 'https://www.youtube.com/watch?v=abcdefghijk&list=PL1')).toBe(true);
    expect(sameMusic(song, 'https://www.youtube.com/watch?v=abcdefghijl')).toBe(false);
    expect(sameMusic('rain', 'rain')).toBe(true);
    expect(sameMusic('rain', 'jazz')).toBe(false);
  });
});

describe('playlist length', () => {
  it('counts songs and rounds to minutes', () => {
    const song = (duration: number | null) => ({
      title: '',
      artist: '',
      page: '',
      cover: '',
      duration,
    });
    expect(totalText([song(200), song(null)])).toBe('3 min');
    expect(totalText([song(7260), song(1800)])).toBe('2 h 31 min');
    expect([countText(1), countText(64)]).toEqual(['1 song', '64 songs']);
  });
});

describe('savedNow', () => {
  it('names the kept video before the search it came from', () => {
    expect(savedNow(status({}))?.name).toBe('A song');
    expect(savedNow(status({ page: 'https://y/2' }))?.name).toBe('Jazz');
  });

  it('is nothing once the music has stopped', () => {
    expect(savedNow(status({ state: 'stopped' }))).toBeNull();
    expect(savedNow(status({ query: 'rock', page: '' }))).toBeNull();
  });
});

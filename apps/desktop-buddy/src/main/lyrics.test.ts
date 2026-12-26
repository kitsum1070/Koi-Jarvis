import type { MenuItemConstructorOptions } from 'electron';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SAMPLE_MS } from '@shared/lyricsSample';
import type { EventSocket } from './jarvis/client';

/** Jarvis as these tests need it: a stream per connection and one answer per route. */
const h = vi.hoisted(() => ({
  url: 'http://127.0.0.1:8000',
  sockets: [] as EventSocket[],
  requests: [] as { path: string; body: unknown }[],
  answers: {} as Record<string, () => Response>,
  sendAll: vi.fn(),
  notice: vi.fn(),
  openSettings: vi.fn(),
}));

vi.mock('electron', () => ({ app: { getVersion: () => '0.1.0' } }));
vi.mock('./settingsWindow', () => ({ openSettings: h.openSettings }));
vi.mock('./ui', () => ({ sendAll: h.sendAll, sendNotice: h.notice }));

/** The real client, talking to a pretend server. */
async function context() {
  const { JarvisClient } = await import('./jarvis/client');
  return {
    store: { get: () => ({ jarvisUrl: h.url }) },
    jarvis: new JarvisClient({
      baseUrl: () => h.url,
      apiKey: () => '',
      fetch: (async (input: string, init?: RequestInit) => {
        const path = new URL(input).pathname;
        h.requests.push({ path, body: init?.body ? JSON.parse(String(init.body)) : undefined });
        const answer = h.answers[path];
        if (!answer) throw new TypeError('fetch failed');
        return answer();
      }) as unknown as typeof fetch,
      socket: () => {
        const s: EventSocket = {
          onopen: null,
          onmessage: null,
          onerror: null,
          onclose: null,
          close: vi.fn(),
          send: vi.fn(),
        };
        h.sockets.push(s);
        return s;
      },
    }),
  };
}

type Lyrics = typeof import('./lyrics');
let lyrics: Lyrics;

const LINES = [{ startMs: 0, endMs: 4000, text: 'la la' }];

function snapshot(
  key: string,
  extra: { show?: boolean; status?: string; lyrics?: Record<string, unknown> } = {},
) {
  return {
    type: 'snapshot',
    v: 1,
    show: extra.show ?? true,
    track: { key, title: `Song ${key}`, artist: 'Band', cover: `cover-${key}` },
    playback: { status: 'playing', positionMs: 0, rate: 1, seq: 1 },
    lyrics: { status: extra.status ?? 'synced', lines: LINES, ...extra.lyrics },
  };
}

function connect(message?: unknown): EventSocket {
  lyrics.startLyrics();
  const s = h.sockets.at(-1)!;
  s.onopen?.({});
  if (message) say(s, message);
  return s;
}

const say = (s: EventSocket, message: unknown) => s.onmessage?.({ data: JSON.stringify(message) });

function item(label: string): MenuItemConstructorOptions {
  const found = lyrics.lyricsMenu().find((i) => i.label === label);
  if (!found) throw new Error(`No menu item "${label}"`);
  return found;
}

const click = (label: string, state: { checked?: boolean } = {}) =>
  (item(label).click as unknown as (i: typeof state) => void)(state);

const enabled = () =>
  lyrics
    .lyricsMenu()
    .filter((i) => i.label && i.enabled)
    .map((i) => i.label);

const said = () => vi.waitFor(() => expect(h.notice).toHaveBeenCalled());

beforeEach(async () => {
  vi.useFakeTimers();
  vi.clearAllMocks();
  h.url = 'http://127.0.0.1:8000';
  h.sockets = [];
  h.requests = [];
  h.answers = {};
  vi.resetModules();
  vi.doMock('./context', context);
  lyrics = await import('./lyrics');
});

afterEach(() => {
  lyrics.stopLyrics();
  vi.useRealTimers();
});

describe('watching the song', () => {
  it('sends each change to every page and tells the tray when the connection changes', () => {
    const trayChanged = vi.fn();
    lyrics.whenShowChanges(trayChanged);
    const s = connect(snapshot('a'));
    expect(lyrics.currentLyrics()).toMatchObject({ connection: 'live', track: { key: 'a' } });
    expect(h.sendAll).toHaveBeenCalledWith('lyrics:view', lyrics.currentLyrics());
    expect(trayChanged).toHaveBeenCalledTimes(1);
    say(s, { type: 'playback', status: 'paused', positionMs: 900 });
    expect(lyrics.currentLyrics().playback.status).toBe('paused');
    expect(trayChanged).toHaveBeenCalledTimes(1);
    say(s, { type: 'display', show: false });
    expect(trayChanged).toHaveBeenCalledTimes(2);
  });

  it('keeps one stream per address, and a new one after the address changes', () => {
    const first = connect();
    lyrics.startLyrics();
    expect(h.sockets).toHaveLength(1);
    h.url = 'http://localhost:9000';
    lyrics.startLyrics();
    expect(first.close).toHaveBeenCalled();
    expect(h.sockets).toHaveLength(2);
  });

  it('does not follow the music of another PC', () => {
    connect(snapshot('a'));
    h.url = 'http://192.168.1.5:8000';
    lyrics.startLyrics();
    expect(h.sockets).toHaveLength(1);
    expect(lyrics.currentLyrics()).toMatchObject({ connection: 'remote', track: null });
  });

  it('opens the stream again after a new key, but only while watching', () => {
    lyrics.reconnectLyrics();
    expect(h.sockets).toHaveLength(0);
    const first = connect(snapshot('a'));
    lyrics.reconnectLyrics();
    expect(first.close).toHaveBeenCalled();
    expect(h.sockets).toHaveLength(2);
    lyrics.stopLyrics();
    expect(lyrics.currentLyrics().connection).toBe('off');
  });
});

describe('the sample song', () => {
  it('covers the real song for its length, then gives it back', () => {
    connect(snapshot('a'));
    lyrics.previewLyrics();
    expect(lyrics.shownLyrics().track?.key).toBe('preview');
    expect(lyrics.currentLyrics().track?.key).toBe('a');
    expect(lyrics.previewState()).toEqual({ on: true, song: 'Song a' });
    vi.advanceTimersByTime(SAMPLE_MS);
    expect(lyrics.shownLyrics().track?.key).toBe('a');
    expect(h.sendAll).toHaveBeenLastCalledWith('lyrics:previewing', { on: false, song: 'Song a' });
  });

  it('starts its time again when played again', () => {
    lyrics.previewLyrics();
    vi.advanceTimersByTime(SAMPLE_MS - 1000);
    lyrics.previewLyrics();
    vi.advanceTimersByTime(2000);
    expect(lyrics.previewState().on).toBe(true);
  });

  it('makes way for a new song but not for news about the same one', () => {
    const s = connect(snapshot('a'));
    lyrics.previewLyrics();
    say(s, snapshot('a', { status: 'plain' }));
    expect(lyrics.previewState().on).toBe(true);
    say(s, snapshot('b'));
    expect(lyrics.previewState().on).toBe(false);
    expect(lyrics.shownLyrics().track?.key).toBe('b');
  });

  it('has no picture, details or timing of its own', async () => {
    connect(snapshot('a'));
    lyrics.previewLyrics();
    expect(await lyrics.songCover()).toBe('');
    expect(await lyrics.songDetails()).toBeNull();
    lyrics.nudgeFromPage(500);
    expect(h.requests).toEqual([]);
  });
});

describe('the picture and details of a song', () => {
  const png = () => new Response('pixels', { headers: { 'content-type': 'image/png' } });

  it('are fetched once per song', async () => {
    h.answers['/v1/lyrics/cover'] = png;
    h.answers['/v1/lyrics/details'] = () => Response.json({ key: 'a', year: '2019' });
    const s = connect(snapshot('a'));
    const data = `data:image/png;base64,${Buffer.from('pixels').toString('base64')}`;
    expect(await lyrics.songCover()).toBe(data);
    expect(await lyrics.songCover()).toBe(data);
    expect((await lyrics.songDetails())?.year).toBe('2019');
    await lyrics.songDetails();
    expect(h.requests.map((r) => r.path)).toEqual(['/v1/lyrics/cover', '/v1/lyrics/details']);
    say(s, snapshot('b'));
    await lyrics.songCover();
    expect(h.requests).toHaveLength(3);
  });

  it('are asked for again after a failure', async () => {
    connect(snapshot('a'));
    expect(await lyrics.songCover()).toBe('');
    expect(await lyrics.songDetails()).toBeNull();
    h.answers['/v1/lyrics/cover'] = png;
    h.answers['/v1/lyrics/details'] = () => Response.json({ key: 'a', album: 'First' });
    expect(await lyrics.songCover()).toMatch(/^data:image\/png/);
    expect((await lyrics.songDetails())?.album).toBe('First');
  });
});

describe('the Lyrics menu', () => {
  it('offers only what applies to the song', () => {
    expect(enabled()).toEqual([]);
    const s = connect(snapshot('a'));
    expect(enabled()).toEqual([
      'Show lyrics',
      'Earlier by 0.5 s',
      'Later by 0.5 s',
      'Wrong lyrics',
      'Look again',
      'Hide for this song',
      'Show full lyrics',
      'Song details',
    ]);
    say(s, snapshot('a', { status: 'plain', lyrics: { hasPlain: true } }));
    expect(enabled()).toEqual([
      'Show lyrics',
      'Wrong lyrics',
      'Look again',
      'Show full lyrics',
      'Song details',
    ]);
    say(s, snapshot('a', { lyrics: { songOffsetMs: 500 } }));
    expect(item('Reset timing').enabled).toBe(true);
    say(s, snapshot('a', { show: false }));
    expect(enabled()).toEqual(['Show lyrics']);
  });

  it('leads to Settings when online lookup is off, and stops the sample song', () => {
    connect(snapshot('a', { status: 'lookup_off' }));
    click('Turn on online lookup in Settings');
    expect(h.openSettings).toHaveBeenCalledOnce();
    lyrics.previewLyrics();
    click('Stop preview');
    expect(lyrics.previewState().on).toBe(false);
  });

  it('moves the timing half a second and says where it ended up', async () => {
    connect(snapshot('a'));
    h.answers['/v1/lyrics/offset'] = () => Response.json({ lyrics: { songOffsetMs: -1000 } });
    click('Later by 0.5 s');
    await said();
    expect(h.requests).toEqual([{ path: '/v1/lyrics/offset', body: { delta_ms: -500 } }]);
    expect(h.notice).toHaveBeenCalledWith({ text: 'Lyrics 1 s later for this song.' });
  });

  it('takes only the direction from the page, and ignores nonsense', async () => {
    connect(snapshot('a'));
    h.answers['/v1/lyrics/offset'] = () => Response.json({ lyrics: { songOffsetMs: 500 } });
    lyrics.nudgeFromPage('nonsense');
    lyrics.nudgeFromPage(undefined);
    lyrics.nudgeFromPage(90_000);
    await said();
    expect(h.requests).toEqual([{ path: '/v1/lyrics/offset', body: { delta_ms: 500 } }]);
  });

  it('says whether other lyrics were found', async () => {
    connect(snapshot('a'));
    h.answers['/v1/lyrics/wrong'] = () => Response.json({ lyrics: { status: 'synced' } });
    click('Wrong lyrics');
    await said();
    expect(h.notice).toHaveBeenLastCalledWith({ text: 'Trying other lyrics for this song.' });
    h.notice.mockClear();
    h.answers['/v1/lyrics/wrong'] = () => Response.json({ lyrics: { status: 'plain' } });
    click('Wrong lyrics');
    await said();
    expect(h.notice).toHaveBeenLastCalledWith({
      text: 'Found other words for this song, but no timing.',
    });
    h.notice.mockClear();
    h.answers['/v1/lyrics/wrong'] = () => Response.json({ lyrics: { status: 'none' } });
    click('Wrong lyrics');
    await said();
    expect(h.notice).toHaveBeenLastCalledWith({
      text: 'No other lyrics found, so they are hidden for this song.',
    });
  });

  const set = (ref: string, extra: Record<string, unknown> = {}) => ({
    ref,
    title: 'Song a',
    artist: 'Band & Co',
    durationMs: 200_000,
    lang: 'ja',
    timed: true,
    ...extra,
  });

  it('lists every set of lyrics found and shows the one picked', async () => {
    const choices = [
      set('lrclib:1'),
      set('lrclib:2', { shown: true }),
      set('lrclib:3', { lang: 'en' }),
    ];
    const s = connect(snapshot('a', { lyrics: { choices } }));
    const menu = () => item('Choose lyrics').submenu as MenuItemConstructorOptions[];
    // The first two read the same, so only the one showing is listed.
    expect(menu().map((i) => [i.label, i.checked])).toEqual([
      ['Song a · Band && Co · 3:20 · Japanese', true],
      ['Song a · Band && Co · 3:20 · English', false],
    ]);
    expect(item('Choose lyrics').enabled).toBe(true);
    h.answers['/v1/lyrics/choose'] = () => Response.json({});
    (menu()[1]!.click as unknown as () => void)();
    await vi.advanceTimersByTimeAsync(0);
    expect(h.requests).toEqual([{ path: '/v1/lyrics/choose', body: { ref: 'lrclib:3' } }]);
    say(s, snapshot('a', { lyrics: { choices: [set('lrclib:2', { shown: true })] } }));
    expect(item('Choose lyrics').enabled).toBe(false);
  });

  it('looks a song up again, and a video that did not look like a song', async () => {
    const s = connect(snapshot('a', { status: 'none' }));
    h.answers['/v1/lyrics/look-again'] = () => Response.json({});
    click('Look again');
    await said();
    expect(h.requests).toEqual([{ path: '/v1/lyrics/look-again', body: {} }]);
    expect(h.notice).toHaveBeenCalledWith({ text: 'Looking for lyrics again.' });
    say(s, snapshot('a', { status: 'not_song' }));
    expect(item('Look for lyrics anyway').enabled).toBe(true);
    say(s, snapshot('a', { status: 'loading' }));
    expect(item('Look again').enabled).toBe(false);
  });

  it('hides lyrics for one song and brings them back', async () => {
    const s = connect(snapshot('a'));
    h.answers['/v1/lyrics/hide-song'] = () => Response.json({});
    click('Hide for this song');
    await said();
    say(s, snapshot('a', { status: 'hidden', lyrics: { hidden: true } }));
    click('Show for this song');
    await vi.waitFor(() => expect(h.notice).toHaveBeenCalledTimes(2));
    expect(h.requests.map((r) => r.body)).toEqual([{ hidden: true }, { hidden: false }]);
  });

  it('shows the whole lyrics under the name of the song', async () => {
    connect(snapshot('a'));
    h.answers['/v1/lyrics/full'] = () => Response.json({ text: ' one\ntwo \n' });
    click('Show full lyrics');
    await said();
    expect(h.notice).toHaveBeenLastCalledWith({ text: 'Song a · Band\n\none\ntwo' });
    h.notice.mockClear();
    h.answers['/v1/lyrics/full'] = () => Response.json({ text: '' });
    click('Show full lyrics');
    await said();
    expect(h.notice).toHaveBeenLastCalledWith({ text: 'No lyrics for this song.' });
  });

  it('switches lyrics off without a word, and explains when it cannot', async () => {
    connect(snapshot('a'));
    h.answers['/v1/lyrics/display'] = () => Response.json({});
    click('Show lyrics', { checked: false });
    await vi.advanceTimersByTimeAsync(0);
    expect(h.requests).toEqual([{ path: '/v1/lyrics/display', body: { show: false } }]);
    expect(h.notice).not.toHaveBeenCalled();
    for (const [answer, text] of [
      [undefined, 'Lyrics need Jarvis running.'],
      [() => Response.json({}, { status: 404 }), 'Update Jarvis to use lyrics.'],
      [() => Response.json({ detail: 'No song.' }, { status: 409 }), 'No song.'],
    ] as const) {
      h.notice.mockClear();
      if (answer) h.answers['/v1/lyrics/display'] = answer;
      else delete h.answers['/v1/lyrics/display'];
      click('Show lyrics', { checked: true });
      await said();
      expect(h.notice).toHaveBeenCalledWith({ text, error: true });
    }
  });
});

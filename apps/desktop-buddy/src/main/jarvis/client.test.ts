import { createServer } from 'node:http';
import type { AddressInfo } from 'node:net';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { JarvisClient, JarvisCutOffError, type EventSocket } from './client';

class FakeSocket implements EventSocket {
  onopen: ((ev: unknown) => void) | null = null;
  onmessage: ((ev: { data: unknown }) => void) | null = null;
  onerror: ((ev: unknown) => void) | null = null;
  onclose: ((ev: unknown) => void) | null = null;
  sent: string[] = [];
  closed = false;
  constructor(
    readonly url: string,
    readonly protocols: string[],
  ) {}
  send(data: string) {
    this.sent.push(data);
  }
  close() {
    this.closed = true;
  }
}

function setup(fetchStatus: number | 'down') {
  const sockets: FakeSocket[] = [];
  const fetch = vi.fn(async () => {
    if (fetchStatus === 'down') throw new TypeError('fetch failed');
    return new Response(JSON.stringify({ detail: 'Not Found' }), { status: fetchStatus });
  });
  const client = new JarvisClient({
    baseUrl: () => 'http://127.0.0.1:8000',
    apiKey: () => 'k',
    fetch: fetch as unknown as typeof globalThis.fetch,
    socket: (url, protocols) => {
      const s = new FakeSocket(url, protocols);
      sockets.push(s);
      return s;
    },
  });
  return { client, sockets, fetch };
}

describe('lyrics stream', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('says hello, passes messages on, and asks for a snapshot on resync', () => {
    const { client, sockets } = setup(200);
    const messages: unknown[] = [];
    const watch = client.watchLyrics(
      (m) => messages.push(m),
      () => {},
      { client: 'test' },
    );
    const s = sockets[0]!;
    expect(s.url).toBe('ws://127.0.0.1:8000/v1/lyrics/stream');
    expect(s.protocols[0]).toBe('openjarvis.auth.v1');
    s.onopen?.({});
    expect(JSON.parse(s.sent[0]!)).toEqual({ type: 'hello', v: 1, want: true, client: 'test' });
    s.onmessage?.({ data: '{"type":"display","show":false}' });
    s.onmessage?.({ data: 'not json' });
    expect(messages).toEqual([{ type: 'display', show: false }]);
    watch.resync();
    expect(JSON.parse(s.sent[1]!)).toEqual({ type: 'resync' });
    watch.stop();
    expect(s.closed).toBe(true);
  });

  it('tells an old Jarvis from one that is not running', async () => {
    for (const [status, expected] of [
      [404, 'update'],
      [401, 'auth'],
      ['down', 'offline'],
    ] as const) {
      const { client, sockets } = setup(status);
      const states: string[] = [];
      const watch = client.watchLyrics(
        () => {},
        (c) => states.push(c),
      );
      sockets[0]!.onclose?.({});
      await vi.waitFor(() => expect(states).toEqual([expected]));
      watch.stop();
    }
  });

  it('retries every 3 s for a minute without Jarvis, then every 15 s', async () => {
    const { client, sockets } = setup('down');
    let t = 0;
    const watch = client.watchLyrics(
      () => {},
      () => {},
      { now: () => t },
    );
    const fail = async () => {
      sockets.at(-1)!.onclose?.({});
      await vi.waitFor(() => expect(vi.getTimerCount()).toBe(1));
    };
    await fail();
    t += 3000;
    vi.advanceTimersByTime(3000);
    expect(sockets).toHaveLength(2);
    t = 61_000;
    await fail();
    vi.advanceTimersByTime(3000);
    expect(sockets).toHaveLength(2);
    vi.advanceTimersByTime(12_000);
    expect(sockets).toHaveLength(3);
    // Once up, a later loss starts the quick retries again.
    sockets[2]!.onopen?.({});
    t = 100_000;
    await fail();
    vi.advanceTimersByTime(3000);
    expect(sockets).toHaveLength(4);
    watch.stop();
  });
});

describe('requests to Jarvis', () => {
  /** A client whose server always gives `answer`, and what it was sent. */
  function serve(answer: () => Response | Promise<Response>) {
    const sent: { method?: string; path: string; body: unknown }[] = [];
    const client = new JarvisClient({
      baseUrl: () => 'http://127.0.0.1:8000',
      apiKey: () => '',
      fetch: (async (url: string, init?: RequestInit) => {
        const body = init?.body ? JSON.parse(String(init.body)) : undefined;
        sent.push({ method: init?.method, path: new URL(url).pathname, body });
        return answer();
      }) as unknown as typeof fetch,
    });
    return { client, sent };
  }

  it('asks about a restart, asks for one and cancels it', async () => {
    const { client, sent } = serve(() => Response.json({ instance: 'a', waiting: true }));
    expect(await client.restartState()).toMatchObject({ instance: 'a', waiting: true });
    await client.restart('now');
    await client.cancelRestart();
    expect(sent).toEqual([
      { method: 'GET', path: '/v1/server/restart', body: undefined },
      { method: 'POST', path: '/v1/server/restart', body: { when: 'now' } },
      { method: 'DELETE', path: '/v1/server/restart', body: undefined },
    ]);
  });

  it('knows a Jarvis that cannot restart itself yet, and passes on a refusal', async () => {
    const tooOld = /cannot restart itself yet/;
    const page = serve(() => new Response('<!doctype html>'));
    await expect(page.client.restartState()).rejects.toThrow(tooOld);
    const missing = serve(() => Response.json({ detail: 'Not Found' }, { status: 404 }));
    await expect(missing.client.restartState()).rejects.toThrow(tooOld);
    const refused = serve(() => Response.json({ detail: 'A mistake.' }, { status: 409 }));
    await expect(refused.client.restart('idle')).rejects.toThrow('A mistake.');
  });

  it('moves or resets the timing of a song and reads back where it is', async () => {
    const { client, sent } = serve(() => Response.json({ lyrics: { songOffsetMs: 750 } }));
    expect(await client.lyricsOffset({ deltaMs: 499.6 })).toBe(750);
    await client.lyricsOffset({ reset: true });
    expect(sent.map((r) => r.body)).toEqual([{ delta_ms: 500 }, { reset: true }]);
    expect(await serve(() => Response.json({})).client.lyricsOffset({ reset: true })).toBe(0);
  });

  it('gives the cover as a data URL, and nothing for a missing or odd one', async () => {
    const cover = (type: string, status = 200) =>
      serve(
        () => new Response('px', { status, headers: { 'content-type': type } }),
      ).client.lyricsCover();
    expect(await cover('image/jpeg; charset=x')).toBe('data:image/jpeg;base64,cHg=');
    expect(await cover('text/html')).toBe('');
    expect(await cover('image/svg+xml')).toBe('');
    expect(await cover('image/png', 404)).toBe('');
    await expect(cover('image/png', 500)).rejects.toThrow('Jarvis answered with status 500.');
  });

  it('keeps only text from the song details', async () => {
    const { client } = serve(() => Response.json({ key: 'k', year: 2019, album: 'First' }));
    expect(await client.lyricsDetails()).toEqual({
      key: 'k',
      year: '',
      album: 'First',
      videoId: '',
      albumId: '',
    });
  });

  it('uses the method each settings route expects', async () => {
    const { client, sent } = serve(() => Response.json({}));
    await client.updateLyricsSettings({ online: true });
    await client.clearLyrics();
    await client.musicSettings({ volume: 30, defaultQuery: 'lofi' });
    await client.startpageVerify('me@example.com', '123456');
    expect(sent).toEqual([
      { method: 'PUT', path: '/v1/lyrics/settings', body: { online: true } },
      { method: 'DELETE', path: '/v1/lyrics/cache', body: undefined },
      {
        method: 'POST',
        path: '/v1/buddy/music/settings',
        body: { volume: 30, default_query: 'lofi' },
      },
      {
        method: 'POST',
        path: '/v1/buddy/startpage/verify',
        body: { email: 'me@example.com', code: '123456' },
      },
    ]);
  });

  it('finds, opens and plays music on YouTube Music', async () => {
    const { client, sent } = serve(() => Response.json({ results: [{ title: 'Rain' }] }));
    expect(await client.findMusic('rain', 'songs')).toEqual([{ title: 'Rain' }]);
    await client.playlist('https://y/list');
    await client.playPlaylist({ link: 'https://y/list', start: 2 });
    await client.previousMusic();
    await client.shuffleMusic(true);
    await client.seekMusic(90);
    await client.previewMusic('');
    await client.changePlaylist({ kind: 'move', link: 'l', item: 'i', to: 3 });
    await client.findOwnSongs('rain');
    expect(sent.map((s) => [s.path.replace('/v1/buddy/music', ''), s.body])).toEqual([
      ['/find', { query: 'rain', kind: 'songs' }],
      ['/playlist', { link: 'https://y/list' }],
      ['/playlist/play', { link: 'https://y/list', start: 2 }],
      ['/previous', {}],
      ['/shuffle', { shuffle: true }],
      ['/seek', { seconds: 90 }],
      ['/preview', { page: '' }],
      ['/playlist/move', { link: 'l', item: 'i', to: 3 }],
      ['/account/find', { query: 'rain' }],
    ]);
  });

  it('says when a reply was cut off halfway, as Jarvis may already have acted on it', async () => {
    const cutOffBy = (error: Error) =>
      serve(
        () =>
          new Response(
            new ReadableStream({
              start(controller) {
                const chunk = { choices: [{ delta: { content: 'Half a' } }] };
                controller.enqueue(new TextEncoder().encode(`data: ${JSON.stringify(chunk)}\n\n`));
              },
              pull(controller) {
                controller.error(error);
              },
            }),
          ),
      ).client.chat([{ role: 'user', content: 'add milk' }], '');
    const lost = cutOffBy(new TypeError('terminated'));
    await expect(lost).rejects.toBeInstanceOf(JarvisCutOffError);
    await expect(lost).rejects.toThrow('Jarvis stopped before finishing its reply.');
    await expect(cutOffBy(new DOMException('timed out', 'TimeoutError'))).rejects.toThrow(
      'Jarvis took too long to answer.',
    );
  });

  it('sets a reminder again by its number, in seconds as Jarvis counts', async () => {
    const { client, sent } = serve(() => Response.json({ id: 9, due_at: 1_800_000_060 }));
    expect(await client.snoozeReminder(4, 1_800_000_000_000, 'Pills')).toBe(1_800_000_060_000);
    expect(sent).toEqual([
      {
        method: 'POST',
        path: '/v1/daily/reminders/4/later',
        body: { due_at: 1_800_000_000, text: 'Pills' },
      },
    ]);
  });

  it('closes the connection when a reply is stopped, as Jarvis stops on that', async () => {
    const closed = vi.fn();
    const server = createServer((req, res) => {
      res.writeHead(200, { 'content-type': 'text/event-stream' });
      res.write('event: tool_call_start\ndata: {}\n\n');
      req.on('close', closed);
    });
    await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
    try {
      const { port } = server.address() as AddressInfo;
      const client = new JarvisClient({
        baseUrl: () => `http://127.0.0.1:${port}`,
        apiKey: () => '',
      });
      const stop = new AbortController();
      const reply = client.chat(
        [{ role: 'user', content: 'play jazz' }],
        '',
        () => stop.abort(),
        stop.signal,
      );
      await expect(reply).rejects.toThrow();
      await vi.waitFor(() => expect(closed).toHaveBeenCalled());
    } finally {
      server.closeAllConnections();
      server.close();
    }
  });

  it('tells a slow Jarvis from one that is not running', async () => {
    const { client } = serve(() => {
      throw new DOMException('timed out', 'TimeoutError');
    });
    await expect(client.musicStatus()).rejects.toThrow('Jarvis took too long to answer.');
  });
});

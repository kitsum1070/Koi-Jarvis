import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { JarvisClient, type EventSocket } from './client';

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

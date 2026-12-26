import { describe, expect, it, vi } from 'vitest';
import { SETTINGS_VERSION } from '@shared/types';
import { Agent } from '../agent';
import {
  JarvisClient,
  JarvisError,
  JarvisOfflineError,
  SseParser,
  isServerErrorText,
  webSocketProtocols,
  type EventSocket,
  type SocketFactory,
} from '../jarvis/client';
import { jarvisCommand, serveArgs, startJarvis } from '../jarvis/launch';
import { migrateSettings } from '../migrate';
import { JarvisProvider } from './jarvis';

function sse(...frames: string[]): string {
  return frames.map((f) => `${f}\n\n`).join('');
}

function chunk(content: string): string {
  return `data: ${JSON.stringify({ choices: [{ delta: { content } }] })}`;
}

/** A streamed response whose body arrives in the given pieces. */
function streamed(pieces: string[], status = 200): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const p of pieces) controller.enqueue(encoder.encode(p));
      controller.close();
    },
  });
  return new Response(body, { status, headers: { 'content-type': 'text/event-stream' } });
}

class FakeSocket implements EventSocket {
  onopen: ((ev: unknown) => void) | null = null;
  onmessage: ((ev: { data: unknown }) => void) | null = null;
  onerror: ((ev: unknown) => void) | null = null;
  onclose: ((ev: unknown) => void) | null = null;
  closed = false;
  constructor(
    readonly url: string,
    readonly protocols: string[],
  ) {
    queueMicrotask(() => this.onopen?.({}));
  }
  emit(type: string): void {
    this.onmessage?.({ data: JSON.stringify({ type, data: {} }) });
  }
  close(): void {
    this.closed = true;
  }
}

function setup(responses: (url: string, init?: RequestInit) => Response | Promise<Response>) {
  const sockets: FakeSocket[] = [];
  const socket: SocketFactory = (url, protocols) => {
    const s = new FakeSocket(url, protocols);
    sockets.push(s);
    return s;
  };
  const fetchMock = vi.fn(async (input: string | URL | Request, init?: RequestInit) =>
    responses(String(input), init),
  );
  const client = new JarvisClient({
    baseUrl: () => 'http://127.0.0.1:8123/',
    apiKey: () => 'oj_sk_test',
    fetch: fetchMock as unknown as typeof fetch,
    socket,
  });
  return { client, fetchMock, sockets };
}

describe('SseParser', () => {
  it('joins events split across chunks and reads named events', () => {
    const p = new SseParser();
    expect(p.push('data: {"a"')).toEqual([]);
    expect(p.push(':1}\r\n\r\nevent: tool_call_start\ndata: {}\n\n')).toEqual([
      { event: 'message', data: '{"a":1}' },
      { event: 'tool_call_start', data: '{}' },
    ]);
    expect(p.push(': keep-alive\n\n')).toEqual([]);
    expect(p.push('data: [DONE]')).toEqual([]);
    expect(p.flush()).toEqual([{ event: 'message', data: '[DONE]' }]);
  });
});

describe('JarvisClient.watchReminders', () => {
  it('reports due reminders and reconnects after the server goes away', () => {
    vi.useFakeTimers();
    try {
      const { client, sockets } = setup(() => new Response('{}'));
      const seen: unknown[] = [];
      const snoozed: number[] = [];
      const stop = client.watchReminders(
        (r) => seen.push(r),
        (origin) => snoozed.push(origin),
        1000,
      );
      expect(sockets).toHaveLength(1);
      expect(sockets[0]!.url).toBe('ws://127.0.0.1:8123/v1/agents/events?reminders=1&summary=1');
      sockets[0]!.onmessage?.({
        data: JSON.stringify({
          type: 'reminder_due',
          data: { id: 12, origin: 5, text: 'cook dinner', note: 'Due 16:30' },
        }),
      });
      sockets[0]!.onmessage?.({
        data: JSON.stringify({
          type: 'reminder_due',
          data: { text: '2 reminders were missed.', note: 'rent, mum', missed: 2 },
        }),
      });
      // From a Jarvis older than her.
      sockets[0]!.onmessage?.({
        data: JSON.stringify({ type: 'reminder_due', data: { text: 'stretch' } }),
      });
      sockets[0]!.emit('tool_call_start');
      sockets[0]!.onmessage?.({
        data: JSON.stringify({ type: 'reminder_snoozed', data: { id: 12, origin: 5 } }),
      });
      expect(snoozed).toEqual([5]);
      expect(seen).toEqual([
        { id: 12, origin: 5, text: 'cook dinner', note: 'Due 16:30' },
        {
          id: null,
          origin: null,
          text: '2 reminders were missed.',
          note: 'rent, mum',
          missed: 2,
        },
        { id: null, origin: null, text: 'stretch', note: '' },
      ]);
      sockets[0]!.onmessage?.({
        data: JSON.stringify({
          type: 'morning_summary',
          data: { text: 'Today\n10:00 Lecture', note: 'Morning summary' },
        }),
      });
      expect(seen.at(-1)).toEqual({
        id: null,
        origin: -1,
        text: 'Today\n10:00 Lecture',
        note: 'Morning summary',
        summary: true,
      });
      sockets[0]!.onclose?.({});
      vi.advanceTimersByTime(1000);
      expect(sockets).toHaveLength(2);
      stop();
      sockets[1]!.onclose?.({});
      vi.advanceTimersByTime(5000);
      expect(sockets).toHaveLength(2);
      expect(sockets[1]!.closed).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('JarvisClient.chat', () => {
  it('posts the conversation without tools and assembles the streamed reply', async () => {
    const { client, fetchMock } = setup(() =>
      streamed([
        sse(`data: ${JSON.stringify({ choices: [{ delta: { role: 'assistant' } }] })}`),
        sse(chunk('Now playing')).slice(0, 20),
        sse(chunk('Now playing')).slice(20) + sse(chunk(' lofi.'), 'data: [DONE]'),
      ]),
    );
    const reply = await client.chat([{ role: 'user', content: 'bg music' }], 'qwen3:8b');
    expect(reply).toBe('Now playing lofi.');
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe('http://127.0.0.1:8123/v1/chat/completions');
    const headers = init?.headers as Record<string, string>;
    expect(headers['authorization']).toBe('Bearer oj_sk_test');
    expect(headers['content-type']).toBe('application/json');
    const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
    expect(body).toEqual({
      model: 'qwen3:8b',
      messages: [{ role: 'user', content: 'bg music' }],
      stream: true,
      memory_context: false,
      from_koi: true,
    });
    expect(body).not.toHaveProperty('tools');
  });

  it('passes named tool events from the stream on', async () => {
    const { client } = setup(() =>
      streamed([
        sse('event: tool_call_start\ndata: {"tool":"stop_music"}'),
        sse('event: tool_call_end\ndata: {}', chunk('Stopped.'), 'data: [DONE]'),
      ]),
    );
    const events: string[] = [];
    await client.chat([], '', (e) => events.push(e));
    expect(events).toEqual(['tool_call_start', 'tool_call_end']);
  });

  it('shows the reply while it is written, and only when asked to', async () => {
    const { client, fetchMock } = setup(() =>
      streamed([
        sse(
          'event: reply_text\ndata: {"text":"I have "}',
          'event: reply_text\ndata: {"text":"added',
        ),
        sse('event: reply_text\ndata: not json', 'event: reply_withdrawn\ndata: {}'),
        sse('event: reply_text\ndata: {"text":"I could "}', chunk('I could not add it.')),
        sse('data: [DONE]'),
      ]),
    );
    const seen: string[] = [];
    const show = (soFar: string) => seen.push(soFar);
    expect(await client.chat([], '', undefined, undefined, show)).toBe('I could not add it.');
    expect(seen).toEqual(['I have ', 'I have ', 'I have ', '', 'I could ']);
    expect(await client.chat([], '')).toBe('I could not add it.');
    const asked = fetchMock.mock.calls.map(
      ([, init]) => (JSON.parse(String(init?.body)) as { preview?: boolean }).preview,
    );
    expect(asked).toEqual([true, undefined]);
  });

  it('turns an error streamed as content into an error', async () => {
    const { client } = setup(() =>
      streamed([sse(chunk('Sorry, an error occurred: model not found'), 'data: [DONE]')]),
    );
    await expect(client.chat([], '')).rejects.toBeInstanceOf(JarvisError);
    expect(isServerErrorText('All good')).toBe(false);
  });

  it('reports a server that is not running as offline', async () => {
    const { client } = setup(() => {
      throw new TypeError('fetch failed');
    });
    await expect(client.chat([], '')).rejects.toBeInstanceOf(JarvisOfflineError);
    expect(await client.isRunning()).toBe(false);
  });

  it('explains a missing API key and passes server details through', async () => {
    const unauthorised = setup(() => new Response('{}', { status: 401 }));
    await expect(unauthorised.client.chat([], '')).rejects.toThrow(/API key/);
    const bad = setup(() =>
      Response.json({ detail: 'Not a desktop buddy tool.' }, { status: 404 }),
    );
    await expect(bad.client.runTool('stop_music', {})).rejects.toThrow('Not a desktop buddy tool.');
  });
});

describe('JarvisClient buddy routes', () => {
  it('runs a tool and lists models', async () => {
    const { client, fetchMock } = setup((url) =>
      url.endsWith('/v1/models')
        ? Response.json({ data: [{ id: 'qwen3:8b' }, { id: 'gemma3:4b' }] })
        : Response.json({ tool: 'stop_music', success: true, content: 'Music stopped.' }),
    );
    expect(await client.runTool('stop_music', {})).toBe('Music stopped.');
    expect(fetchMock.mock.calls[0]![0]).toBe('http://127.0.0.1:8123/v1/buddy/tools/stop_music');
    expect(await client.listModels()).toEqual(['qwen3:8b', 'gemma3:4b']);
  });

  it('throws the tool message when a tool fails', async () => {
    const { client } = setup(() =>
      Response.json({ success: false, content: 'yt-dlp was not found.' }),
    );
    await expect(client.runTool('play_background_music', {})).rejects.toThrow('yt-dlp');
  });

  it('asks Jarvis to load the model, and never throws', async () => {
    const { client, fetchMock } = setup(() => Response.json({ model: 'qwen3:8b', ready: true }));
    expect(await client.warm()).toBe(true);
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe('http://127.0.0.1:8123/v1/buddy/warm');
    expect(init?.method).toBe('POST');
    expect(JSON.parse(String(init?.body))).toEqual({});
    await client.warm('gemma3:4b');
    expect(JSON.parse(String(fetchMock.mock.calls[1]![1]?.body))).toEqual({ model: 'gemma3:4b' });

    const offline = setup(() => {
      throw new TypeError('fetch failed');
    });
    expect(await offline.client.warm()).toBe(false);
    const older = setup(() => Response.json({ detail: 'Not Found' }, { status: 404 }));
    expect(await older.client.warm()).toBe(false);
  });

  it('stops music for the tray', async () => {
    const { client, fetchMock } = setup(() => Response.json({ stopped: true }));
    expect(await client.stopMusic()).toEqual({ stopped: true });
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe('http://127.0.0.1:8123/v1/buddy/music/stop');
    expect(init?.method).toBe('POST');
  });
});

describe('webSocketProtocols', () => {
  it('encodes the key the way the server expects, and sends nothing without one', () => {
    expect(webSocketProtocols('')).toEqual([]);
    expect(webSocketProtocols('oj_sk_a+b')).toEqual([
      'openjarvis.auth.v1',
      `openjarvis.key.b64url.${Buffer.from('oj_sk_a+b').toString('base64url')}`,
    ]);
  });
});

describe('JarvisProvider.converse', () => {
  it('ends the request when the reply is stopped', async () => {
    const { client, fetchMock } = setup(() => streamed([sse(chunk('Hi.'), 'data: [DONE]')]));
    const { signal } = new AbortController();
    const messages = [{ role: 'user' as const, content: 'hi' }];
    const chat = vi.spyOn(client, 'chat');
    await new JarvisProvider(client, 'm').converse({ system: 's', messages, signal }, () => {});
    expect(chat.mock.calls[0]![3]).toBe(signal);
    expect(fetchMock).toHaveBeenCalled();
  });

  it('moves from thinking to working while a tool runs, then back', async () => {
    let sockets: FakeSocket[] = [];
    const { client, sockets: made } = setup(async () => {
      // The reply arrives while live events are flowing on the socket.
      sockets[0]!.emit('tool_call_start');
      sockets[0]!.emit('tool_call_end');
      return streamed([sse(chunk('Now playing lofi.'), 'data: [DONE]')]);
    });
    sockets = made;
    const provider = new JarvisProvider(client, '');
    const moods: string[] = [];
    const reply = await provider.converse(
      { system: 'sys', messages: [{ role: 'user', content: 'bg music' }] },
      (m) => moods.push(m),
    );
    expect(reply).toBe('Now playing lofi.');
    expect(moods).toEqual(['working', 'thinking']);
    expect(made[0]!.url).toBe('ws://127.0.0.1:8123/v1/agents/events');
    expect(made[0]!.protocols[0]).toBe('openjarvis.auth.v1');
    expect(made[0]!.closed).toBe(true);
  });

  it('sends the system prompt first and drops empty turns', async () => {
    const { client, fetchMock } = setup(() => streamed([sse(chunk('Hi!'), 'data: [DONE]')]));
    await new JarvisProvider(client, 'm').converse(
      {
        system: 'sys',
        messages: [
          { role: 'assistant', content: '' },
          { role: 'user', content: 'hello' },
        ],
      },
      () => {},
    );
    const body = JSON.parse(String(fetchMock.mock.calls[0]![1]?.body)) as {
      messages: unknown[];
    };
    expect(body.messages).toEqual([
      { role: 'system', content: 'sys' },
      { role: 'user', content: 'hello' },
    ]);
  });
});

describe('Agent with Jarvis', () => {
  it('never runs a tool locally and keeps the conversation', async () => {
    const calls: unknown[] = [];
    const { client } = setup((_url, init) => {
      calls.push(JSON.parse(String(init?.body)));
      return streamed([sse(chunk(`Reply ${calls.length}`), 'data: [DONE]')]);
    });
    const runTool = vi.spyOn(client, 'runTool');
    const agent = new Agent(() => new JarvisProvider(client, ''), { jarvis: client });
    const moods: string[] = [];
    expect(await agent.handle('bg music', (m) => moods.push(m))).toBe('Reply 1');
    expect(await agent.handle('louder', () => {})).toBe('Reply 2');
    expect(runTool).not.toHaveBeenCalled();
    expect(moods[0]).toBe('thinking');
    const second = calls[1] as { messages: { role: string; content: string }[] };
    expect(second.messages.slice(1)).toEqual([
      { role: 'user', content: 'bg music' },
      { role: 'assistant', content: 'Reply 1' },
      { role: 'user', content: 'louder' },
    ]);
  });

  it('forgets a turn that failed so the history stays consistent', async () => {
    let fail = true;
    const { client, fetchMock } = setup(() => {
      if (fail) throw new TypeError('fetch failed');
      return streamed([sse(chunk('ok'), 'data: [DONE]')]);
    });
    const agent = new Agent(() => new JarvisProvider(client, ''), { jarvis: client });
    await expect(agent.handle('hi', () => {})).rejects.toBeInstanceOf(JarvisOfflineError);
    fail = false;
    await agent.handle('again', () => {});
    const body = JSON.parse(String(fetchMock.mock.calls.at(-1)![1]?.body)) as {
      messages: { content: string }[];
    };
    expect(body.messages.map((m) => m.content).slice(1)).toEqual(['again']);
  });
});

describe('starting Jarvis', () => {
  it('uses the command from jarvis buddy, else jarvis on PATH', () => {
    expect(jarvisCommand({ OPENJARVIS_CLI: '["C:/py/python.exe","-m","openjarvis.cli"]' })).toEqual(
      ['C:/py/python.exe', '-m', 'openjarvis.cli'],
    );
    expect(jarvisCommand({ OPENJARVIS_CLI: 'not json' })).toEqual(['jarvis']);
    expect(jarvisCommand({})).toEqual(['jarvis']);
    expect(serveArgs('http://localhost:8123')).toEqual([
      'serve',
      '--host',
      '127.0.0.1',
      '--port',
      '8123',
    ]);
  });

  it('spawns serve and waits until it answers', async () => {
    let up = false;
    const spawned: unknown[][] = [];
    const spawner = ((exe: string, args: string[], opts: unknown) => {
      spawned.push([exe, args, opts]);
      const handlers: Record<string, () => void> = {};
      const child = {
        once: (ev: string, fn: () => void) => {
          handlers[ev] = fn;
          if (ev === 'spawn') queueMicrotask(fn);
          return child;
        },
        unref: () => {
          up = true;
        },
      };
      return child;
    }) as never;
    await startJarvis('http://127.0.0.1:8123', async () => up, {
      spawner,
      pollMs: 1,
      waitMs: 1000,
      env: {},
    });
    expect(spawned[0]![0]).toBe('jarvis');
    expect(spawned[0]![1]).toEqual(['serve', '--host', '127.0.0.1', '--port', '8123']);
    expect(spawned[0]![2]).toMatchObject({ detached: true, stdio: 'ignore' });
  });

  it('refuses to start a server on another computer', async () => {
    await expect(startJarvis('http://192.168.1.5:8000', async () => false)).rejects.toThrow(
      /another computer/,
    );
  });
});

describe('migrateSettings', () => {
  it('makes Jarvis the brain once and honours the address from jarvis buddy', () => {
    const old = migrateSettings({ provider: 'ollama' }, {});
    expect(old.provider).toBe('jarvis');
    expect(old.settingsVersion).toBe(SETTINGS_VERSION);
    const chosen = migrateSettings({ provider: 'gemini', settingsVersion: 2 }, {});
    expect(chosen.provider).toBe('gemini');
    const fromEnv = migrateSettings({}, { OPENJARVIS_URL: 'http://127.0.0.1:9001' });
    expect(fromEnv.jarvisUrl).toBe('http://127.0.0.1:9001');
    expect(fromEnv.models.jarvis).toBe('');
  });
});

describe('Agent with a fallback model', () => {
  it('runs the tools the model asks for in Jarvis', async () => {
    const { client, fetchMock } = setup(() =>
      Response.json({ success: true, content: 'Music stopped.' }),
    );
    let round = 0;
    const fallback = {
      id: 'ollama',
      listModels: async () => [],
      chat: async () =>
        round++ === 0
          ? { text: '', toolCalls: [{ id: 'c1', name: 'stop_music', args: {} }] }
          : { text: 'Stopped it for you.', toolCalls: [] },
    };
    const agent = new Agent(() => fallback, { jarvis: client });
    const moods: string[] = [];
    expect(await agent.handle('stop music', (m) => moods.push(m))).toBe('Stopped it for you.');
    expect(fetchMock.mock.calls[0]![0]).toBe('http://127.0.0.1:8123/v1/buddy/tools/stop_music');
    expect(moods).toEqual(['thinking', 'working', 'thinking']);
  });
});

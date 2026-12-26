/**
 * Talks to the local Jarvis server: chat replies (streamed), live tool events
 * for the buddy's moods, the lyrics of the song playing, and the small
 * `/v1/buddy` routes for music, start page sign-in and running a buddy tool directly.
 */
import contract from '@shared/client-contract.json';
import { LYRICS_PROTOCOL } from '@shared/lyrics';
import type {
  MusicMatch,
  MusicRequest,
  MusicPatch,
  MusicSettings,
  MusicStatus,
  OwnPlaylist,
  Playlist,
  PlaylistChange,
  PlaylistMatch,
  PlaylistRequest,
  Song,
  YouTubeAccount,
} from '@shared/music';
import { MAX_LOOKUP_CHARS, type LookupResult, type TextResult } from '@shared/translate';
import type { LyricsConnection, LyricsSettings, SongDetails, StartpageStatus } from '@shared/types';

/** Jarvis did not answer at all: the server is not running at that address. */
export class JarvisOfflineError extends Error {
  constructor(readonly url: string) {
    super(`Jarvis is not running at ${url}.`);
    this.name = 'JarvisOfflineError';
  }
}

/** Jarvis answered, but with a problem the user should see. */
export class JarvisError extends Error {
  constructor(
    message: string,
    readonly status?: number,
  ) {
    super(message);
    this.name = 'JarvisError';
  }
}

/** Jarvis had the message, but its answer never came or stopped halfway. */
export class JarvisCutOffError extends JarvisError {
  constructor(message: string) {
    super(message);
    this.name = 'JarvisCutOffError';
  }
}

export interface ChatTurn {
  role: 'system' | 'user' | 'assistant';
  content: string;
}

/** What the server reports while a reply is being made. */
export type JarvisEvent = 'tool_call_start' | 'tool_call_end' | 'inference_start';

/** A reminder set with Jarvis that has just come due. */
export interface DueReminder {
  /** Its number in Jarvis, for setting it again; null from a Jarvis that does not say. */
  id: number | null;
  /** The same for its repeats and snoozed copies; null from a Jarvis that does not say. */
  origin: number | null;
  text: string;
  /** "Due 16:30", or when it was due if Jarvis was closed then. */
  note: string;
  /** It stands for this many reminders that were missed, too old to show one by one. */
  missed?: number;
  /** It is the morning summary, which waits to be read like a reminder. */
  summary?: true;
}

/** What the server says about restarting itself. */
export interface RestartState {
  /** Different for every start. */
  instance: string;
  /** Why it cannot restart itself, or nothing. */
  problem: string;
  /** What is under way, a sentence each. */
  busy: string[];
  /** It restarts once nothing is under way. */
  waiting: boolean;
  restarting: boolean;
  /** Why a restart that was waiting did not happen. */
  error: string;
}

/** Stands in for a reminder's origin, so that a new summary replaces one not read yet. */
const SUMMARY_ORIGIN = -1;

export interface SseEvent {
  event: string;
  data: string;
}

/** Splits a `text/event-stream` body into events as chunks arrive. */
export class SseParser {
  private buffer = '';

  push(chunk: string): SseEvent[] {
    this.buffer += chunk.replace(/\r\n?/g, '\n');
    const out: SseEvent[] = [];
    let end = this.buffer.indexOf('\n\n');
    while (end !== -1) {
      const block = this.buffer.slice(0, end);
      this.buffer = this.buffer.slice(end + 2);
      const parsed = parseBlock(block);
      if (parsed) out.push(parsed);
      end = this.buffer.indexOf('\n\n');
    }
    return out;
  }

  /** Whatever is left when the stream closes without a final blank line. */
  flush(): SseEvent[] {
    const rest = this.buffer;
    this.buffer = '';
    const parsed = rest.trim() ? parseBlock(rest) : null;
    return parsed ? [parsed] : [];
  }
}

function parseBlock(block: string): SseEvent | null {
  let event = 'message';
  const data: string[] = [];
  for (const line of block.split('\n')) {
    if (line === '' || line.startsWith(':')) continue;
    const colon = line.indexOf(':');
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? '' : line.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'event') event = value;
    else if (field === 'data') data.push(value);
  }
  if (data.length === 0 && event === 'message') return null;
  return { event, data: data.join('\n') };
}

/** The words in a `reply_text` event; none when it cannot be read. */
function textIn(data: string): string {
  try {
    const { text } = JSON.parse(data) as { text?: unknown };
    return typeof text === 'string' ? text : '';
  } catch {
    return '';
  }
}

/** Error text the server streams as reply content when the agent fails. */
const SERVER_ERROR_PREFIXES = [
  'Sorry, an error occurred:',
  'The model returned an error:',
  "The input is too long for the model's context window.",
  'Error during generation:',
];

export function isServerErrorText(text: string): boolean {
  const t = text.trim();
  return SERVER_ERROR_PREFIXES.some((p) => t.startsWith(p));
}

/** The browser-safe WebSocket credential format the server accepts. */
export function webSocketProtocols(apiKey: string): string[] {
  if (!apiKey) return [];
  const encoded = Buffer.from(apiKey, 'utf8').toString('base64url');
  return [contract.wsAuthProtocol, `openjarvis.key.b64url.${encoded}`];
}

/** The subset of the WebSocket API the client needs, so tests can fake it. */
export interface EventSocket {
  onopen: ((ev: unknown) => void) | null;
  onmessage: ((ev: { data: unknown }) => void) | null;
  onerror: ((ev: unknown) => void) | null;
  onclose: ((ev: unknown) => void) | null;
  close(): void;
  send?(data: string): void;
}

/** A running watch on the lyrics stream. */
export interface LyricsWatch {
  stop(): void;
  /** Asks Jarvis for a fresh snapshot, after sleep or when the page was recreated. */
  resync(): void;
}

export interface LyricsWatchOptions {
  /** Sent in the hello, so Jarvis's log says who is listening. */
  client?: string;
  /** Retries this often for the first `fastForMs` without Jarvis, then every `slowMs`. */
  fastMs?: number;
  fastForMs?: number;
  slowMs?: number;
  now?: () => number;
}

/** A playing song's whole lyrics, as text. */
export interface FullLyrics {
  track: { title: string; artist: string } | null;
  status: string;
  text: string;
}

const TOO_SLOW = 'Jarvis took too long to answer.';

export type SocketFactory = (url: string, protocols: string[]) => EventSocket;

function isTimeout(e: unknown): boolean {
  return e instanceof Error && (e.name === 'TimeoutError' || e.name === 'AbortError');
}

const defaultSocketFactory: SocketFactory = (url, protocols) =>
  new WebSocket(url, protocols) as unknown as EventSocket;

export interface JarvisClientOptions {
  baseUrl: () => string;
  apiKey: () => string;
  fetch?: typeof fetch;
  socket?: SocketFactory;
  /** How long a reply may take, including tool runs. */
  replyTimeoutMs?: number;
}

export class JarvisClient {
  private readonly fetchImpl: typeof fetch;
  private readonly socketFactory: SocketFactory;
  private readonly replyTimeoutMs: number;

  constructor(private readonly options: JarvisClientOptions) {
    this.fetchImpl = options.fetch ?? ((...args) => fetch(...args));
    this.socketFactory = options.socket ?? defaultSocketFactory;
    this.replyTimeoutMs = options.replyTimeoutMs ?? 5 * 60_000;
  }

  get baseUrl(): string {
    return this.options.baseUrl().trim().replace(/\/+$/, '');
  }

  private headers(json: boolean): Record<string, string> {
    const h: Record<string, string> = {};
    if (json) h['content-type'] = 'application/json';
    const key = this.options.apiKey();
    if (key) h['authorization'] = `Bearer ${key}`;
    return h;
  }

  private async send(
    path: string,
    init: { method?: string; body?: unknown; timeoutMs?: number; signal?: AbortSignal } = {},
  ): Promise<Response> {
    const url = `${this.baseUrl}${path}`;
    const timeout = AbortSignal.timeout(init.timeoutMs ?? 15_000);
    let res: Response;
    try {
      res = await this.fetchImpl(url, {
        method: init.method ?? (init.body === undefined ? 'GET' : 'POST'),
        headers: this.headers(init.body !== undefined),
        body: init.body === undefined ? undefined : JSON.stringify(init.body),
        signal: init.signal ? AbortSignal.any([init.signal, timeout]) : timeout,
      });
    } catch (e) {
      if (isTimeout(e)) throw new JarvisCutOffError(TOO_SLOW);
      throw new JarvisOfflineError(this.baseUrl);
    }
    if (res.status === 401) {
      throw new JarvisError('Jarvis wants an API key. Add it in settings.', 401);
    }
    if (!res.ok) {
      let detail = `Jarvis answered with status ${res.status}.`;
      try {
        const body = (await res.json()) as { detail?: unknown };
        if (typeof body.detail === 'string' && body.detail) detail = body.detail;
      } catch {
        // keep the status message
      }
      throw new JarvisError(detail, res.status);
    }
    return res;
  }

  private async json<T>(
    path: string,
    init?: { method?: string; body?: unknown; timeoutMs?: number; signal?: AbortSignal },
  ): Promise<T> {
    return (await (await this.send(path, init)).json()) as T;
  }

  /** Whether the server answers at all (a 503 still means it is up). */
  async isRunning(): Promise<boolean> {
    try {
      await this.fetchImpl(`${this.baseUrl}/health`, { signal: AbortSignal.timeout(2000) });
      return true;
    } catch {
      return false;
    }
  }

  restartState(): Promise<RestartState> {
    return this.askRestart({});
  }

  /** Has the server restart once nothing is under way, or now. */
  restart(when: 'idle' | 'now'): Promise<RestartState> {
    return this.askRestart({ body: { when } });
  }

  cancelRestart(): Promise<RestartState> {
    return this.askRestart({ method: 'DELETE' });
  }

  private async askRestart(init: { method?: string; body?: unknown }): Promise<RestartState> {
    const tooOld = 'This Jarvis cannot restart itself yet. Quit Jarvis and open it again once.';
    try {
      const state = await this.json<RestartState>('/v1/server/restart', {
        ...init,
        timeoutMs: 5000,
      });
      if (typeof state.instance === 'string') return state;
    } catch (e) {
      const unknown = e instanceof JarvisError && (e.status === 404 || e.status === 405);
      // An older server answers with the dashboard's page.
      if (!unknown && !(e instanceof SyntaxError)) throw e;
    }
    throw new JarvisError(tooOld);
  }

  async listModels(): Promise<string[]> {
    const body = await this.json<{ data?: { id: string }[] }>('/v1/models');
    return (body.data ?? []).map((m) => m.id).filter(Boolean);
  }

  /**
   * Streams one reply from the server's agent, which runs Jarvis's own tools.
   * Named `tool_call_*` events in the stream are passed to `onEvent` too.
   * Aborting `signal` closes the connection, on which Jarvis stops working on the reply.
   *
   * `onText` gets the whole text so far while the reply is being written. It is a preview:
   * an empty text takes it back, and the reply this resolves to replaces it.
   */
  async chat(
    messages: ChatTurn[],
    model: string,
    onEvent: (event: JarvisEvent) => void = () => {},
    signal?: AbortSignal,
    onText?: (text: string) => void,
  ): Promise<string> {
    const res = await this.send('/v1/chat/completions', {
      // memory_context: false keeps note excerpts out of her prompt. They are
      // rarely relevant to a desktop command, and because they change with
      // every message, the model would have to read the whole prompt afresh
      // each time instead of reusing what it read for the previous one.
      // from_koi: true lets Jarvis delete its record of this request after 30 days.
      body: {
        model,
        messages,
        stream: true,
        memory_context: false,
        from_koi: true,
        ...(onText && { preview: true }),
      },
      timeoutMs: this.replyTimeoutMs,
      signal,
    });
    const parser = new SseParser();
    let text = '';
    let preview = '';
    const handle = (events: SseEvent[]): boolean => {
      for (const ev of events) {
        if (ev.event === 'tool_call_start' || ev.event === 'tool_call_end') {
          onEvent(ev.event);
          continue;
        }
        if (ev.event === 'reply_text' || ev.event === 'reply_withdrawn') {
          preview = ev.event === 'reply_text' ? preview + textIn(ev.data) : '';
          onText?.(preview);
          continue;
        }
        if (ev.event !== 'message') continue;
        if (ev.data.trim() === '[DONE]') return true;
        try {
          const chunk = JSON.parse(ev.data) as {
            choices?: { delta?: { content?: string | null } }[];
          };
          text += chunk.choices?.[0]?.delta?.content ?? '';
        } catch {
          // not JSON: ignore keep-alives and unknown frames
        }
      }
      return false;
    };
    if (!res.body) {
      handle(parser.push(await res.text()));
      handle(parser.flush());
    } else {
      const decoder = new TextDecoder();
      const reader = res.body.getReader();
      let done = false;
      while (!done) {
        const { value, done: ended } = await reader.read().catch((e: unknown) => {
          throw new JarvisCutOffError(
            isTimeout(e) ? TOO_SLOW : 'Jarvis stopped before finishing its reply.',
          );
        });
        if (ended) break;
        done = handle(parser.push(decoder.decode(value, { stream: true })));
      }
      if (done) await reader.cancel().catch(() => {});
      else handle(parser.flush());
    }
    const reply = text.trim();
    if (isServerErrorText(reply)) throw new JarvisError(reply);
    return reply;
  }

  /**
   * Listens to the server's live agent events. Resolves once connected (or
   * after a short wait if events are unavailable) with a function that stops.
   */
  watchEvents(onEvent: (event: JarvisEvent) => void, waitMs = 800): Promise<() => void> {
    return new Promise((resolve) => {
      let socket: EventSocket;
      const stop = () => {
        try {
          socket.close();
        } catch {
          // already closed
        }
      };
      const url = `${this.baseUrl.replace(/^http/i, 'ws')}/v1/agents/events`;
      try {
        socket = this.socketFactory(url, webSocketProtocols(this.options.apiKey()));
      } catch {
        resolve(() => {});
        return;
      }
      const timer = setTimeout(() => resolve(stop), waitMs);
      const ready = () => {
        clearTimeout(timer);
        resolve(stop);
      };
      socket.onopen = ready;
      socket.onerror = ready;
      socket.onclose = ready;
      socket.onmessage = (ev) => {
        try {
          const payload = JSON.parse(String(ev.data)) as { type?: string };
          if (
            payload.type === 'tool_call_start' ||
            payload.type === 'tool_call_end' ||
            payload.type === 'inference_start'
          ) {
            onEvent(payload.type);
          }
        } catch {
          // ignore anything that is not an event
        }
      };
    });
  }

  /**
   * Stays connected to the server's events for as long as the buddy runs and
   * calls `onReminder` when a reminder comes due or the morning summary is there, and `onSnoozed` with its
   * origin when one is set again, here or anywhere else. Reconnects every
   * `retryMs` while Jarvis is down. Returns a function that stops watching.
   */
  watchReminders(
    onReminder: (reminder: DueReminder) => void,
    onSnoozed: (origin: number) => void = () => {},
    retryMs = 15_000,
  ): () => void {
    let stopped = false;
    let socket: EventSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const retry = () => {
      socket = null;
      if (!stopped && !timer) {
        timer = setTimeout(() => {
          timer = null;
          connect();
        }, retryMs);
      }
    };
    const connect = () => {
      if (stopped) return;
      const url = `${this.baseUrl.replace(/^http/i, 'ws')}/v1/agents/events?reminders=1&summary=1`;
      try {
        socket = this.socketFactory(url, webSocketProtocols(this.options.apiKey()));
      } catch {
        retry();
        return;
      }
      socket.onclose = retry;
      socket.onerror = () => {};
      socket.onmessage = (ev) => {
        try {
          const payload = JSON.parse(String(ev.data)) as {
            type?: string;
            data?: Record<'id' | 'origin' | 'text' | 'note' | 'missed', unknown>;
          };
          if (payload.type === 'reminder_snoozed' && typeof payload.data?.origin === 'number') {
            onSnoozed(payload.data.origin);
          }
          if (payload.type === 'morning_summary' && typeof payload.data?.text === 'string') {
            onReminder({
              id: null,
              origin: SUMMARY_ORIGIN,
              text: payload.data.text,
              note: typeof payload.data.note === 'string' ? payload.data.note : '',
              summary: true,
            });
          }
          if (payload.type === 'reminder_due' && typeof payload.data?.text === 'string') {
            const { id, origin, missed } = payload.data;
            onReminder({
              id: typeof id === 'number' ? id : null,
              origin: typeof origin === 'number' ? origin : null,
              text: payload.data.text,
              note: typeof payload.data.note === 'string' ? payload.data.note : '',
              ...(typeof missed === 'number' && { missed }),
            });
          }
        } catch {
          // ignore anything that is not an event
        }
      };
    };
    connect();
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
      try {
        socket?.close();
      } catch {
        // already closed
      }
    };
  }

  /**
   * Sets a reminder that has gone off again for `dueAt` (ms). Resolves to when it is due now.
   * Jarvis refuses if `id` is no longer the reminder that says `text`.
   */
  async snoozeReminder(id: number, dueAt: number, text: string): Promise<number> {
    const later = await this.json<{ due_at: number }>(`/v1/daily/reminders/${id}/later`, {
      body: { due_at: dueAt / 1000, text },
    });
    return later.due_at * 1000;
  }

  /**
   * Stays connected to Jarvis's lyrics stream while the buddy is on screen.
   * Every message goes to `onMessage` as parsed JSON (see applyLyricsMessage);
   * `onConnection` hears why there is no stream: Jarvis is not running, is too
   * old to have lyrics, or wants an API key. Reconnects every 3 s for the first
   * minute without Jarvis (it is often just starting), then every 15 s.
   */
  watchLyrics(
    onMessage: (message: unknown) => void,
    onConnection: (state: Exclude<LyricsConnection, 'live' | 'off' | 'remote'>) => void,
    options: LyricsWatchOptions = {},
  ): LyricsWatch {
    const fastMs = options.fastMs ?? 3000;
    const fastForMs = options.fastForMs ?? 60_000;
    const slowMs = options.slowMs ?? 15_000;
    const now = options.now ?? Date.now;
    let stopped = false;
    let socket: EventSocket | null = null;
    let open = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    /** When the stream was last lost (or first tried); null while it is up. */
    let lostAt: number | null = now();

    const retry = (slow = false) => {
      if (stopped || timer) return;
      lostAt ??= now();
      const delay = slow || now() - lostAt >= fastForMs ? slowMs : fastMs;
      timer = setTimeout(() => {
        timer = null;
        connect();
      }, delay);
    };

    // A refused handshake says nothing about why; one plain request does.
    const diagnose = async () => {
      try {
        await this.send('/v1/lyrics/now', { timeoutMs: 3000 });
        onConnection('offline');
        retry();
      } catch (e) {
        if (stopped) return;
        if (e instanceof JarvisError && e.status === 404) {
          onConnection('update');
          retry(true);
        } else if (e instanceof JarvisError && e.status === 401) {
          onConnection('auth');
          retry(true);
        } else {
          onConnection('offline');
          retry();
        }
      }
    };

    const connect = () => {
      if (stopped) return;
      const url = `${this.baseUrl.replace(/^http/i, 'ws')}/v1/lyrics/stream`;
      let s: EventSocket;
      try {
        s = this.socketFactory(url, webSocketProtocols(this.options.apiKey()));
      } catch {
        onConnection('offline');
        retry();
        return;
      }
      socket = s;
      open = false;
      s.onopen = () => {
        if (socket !== s) return;
        open = true;
        lostAt = null;
        s.send?.(
          JSON.stringify({
            type: 'hello',
            v: LYRICS_PROTOCOL,
            want: true,
            client: options.client ?? 'desktop-buddy',
          }),
        );
      };
      s.onerror = () => {};
      s.onclose = () => {
        if (socket !== s) return;
        socket = null;
        const wasOpen = open;
        open = false;
        if (stopped) return;
        if (wasOpen) {
          onConnection('offline');
          retry();
        } else {
          void diagnose();
        }
      };
      s.onmessage = (ev) => {
        if (socket !== s) return;
        try {
          onMessage(JSON.parse(String(ev.data)));
        } catch {
          // not JSON: ignore
        }
      };
    };

    connect();
    return {
      stop: () => {
        stopped = true;
        if (timer) clearTimeout(timer);
        timer = null;
        const s = socket;
        socket = null;
        try {
          s?.close();
        } catch {
          // already closed
        }
      },
      resync: () => {
        if (!open || !socket) return;
        try {
          socket.send?.(JSON.stringify({ type: 'resync' }));
        } catch {
          // the close handler reconnects
        }
      },
    };
  }

  lyricsFull(): Promise<FullLyrics> {
    return this.json('/v1/lyrics/full');
  }

  /** Lyrics on or off, for every client and chat. */
  async lyricsDisplay(show: boolean): Promise<void> {
    await this.json('/v1/lyrics/display', { body: { show } });
  }

  /** Moves this song's lyrics; positive shows them earlier. Resolves to the song's new offset. */
  async lyricsOffset(change: { deltaMs: number } | { reset: true }): Promise<number> {
    const body = 'reset' in change ? { reset: true } : { delta_ms: Math.round(change.deltaMs) };
    const snap = await this.json<{ lyrics?: { songOffsetMs?: number } }>('/v1/lyrics/offset', {
      body,
    });
    return snap.lyrics?.songOffsetMs ?? 0;
  }

  /** Rejects the lyrics showing; resolves to the status of whatever replaced them. */
  async lyricsWrong(): Promise<string> {
    const snap = await this.json<{ lyrics?: { status?: string } }>('/v1/lyrics/wrong', {
      body: {},
    });
    return snap.lyrics?.status ?? 'none';
  }

  /** Shows one of the lyrics found for the song, now and whenever it plays. */
  async lyricsChoose(ref: string): Promise<void> {
    await this.json('/v1/lyrics/choose', { body: { ref } });
  }

  /** Looks the playing song up afresh; the answer comes over the stream. */
  async lyricsLookAgain(): Promise<void> {
    await this.json('/v1/lyrics/look-again', { body: {} });
  }

  async lyricsHideSong(hidden: boolean): Promise<void> {
    await this.json('/v1/lyrics/hide-song', { body: { hidden } });
  }

  /** The playing song's cover art as a data URL; empty when the player gave none. */
  async lyricsCover(): Promise<string> {
    let res: Response;
    try {
      res = await this.send('/v1/lyrics/cover', { timeoutMs: 5000 });
    } catch (e) {
      if (e instanceof JarvisError && e.status === 404) return '';
      throw e;
    }
    const type = (res.headers.get('content-type') ?? '').split(';')[0]!.trim();
    if (!/^image\/(png|jpeg|webp|gif)$/.test(type)) return '';
    const bytes = Buffer.from(await res.arrayBuffer());
    return `data:${type};base64,${bytes.toString('base64')}`;
  }

  /** The playing song's year, album and YouTube Music page, when Jarvis can find them. */
  async lyricsDetails(): Promise<SongDetails> {
    const raw = await this.json<Record<string, unknown>>('/v1/lyrics/details', {
      timeoutMs: 20_000,
    });
    const text = (v: unknown) => (typeof v === 'string' ? v : '');
    return {
      key: text(raw['key']),
      year: text(raw['year']),
      album: text(raw['album']),
      videoId: text(raw['videoId']),
      albumId: text(raw['albumId']),
    };
  }

  lyricsSettings(): Promise<LyricsSettings> {
    return this.json('/v1/lyrics/settings');
  }

  updateLyricsSettings(patch: Partial<LyricsSettings>): Promise<LyricsSettings> {
    return this.json('/v1/lyrics/settings', { method: 'PUT', body: patch });
  }

  async clearLyrics(): Promise<void> {
    await this.json('/v1/lyrics/cache', { method: 'DELETE' });
  }

  /**
   * Asks Jarvis to load the reply model now, so the next message does not
   * wait for it. Empty `model` means the model Jarvis serves. Resolves to
   * whether the model is ready; never throws.
   */
  async warm(model = ''): Promise<boolean> {
    try {
      const res = await this.json<{ ready?: boolean }>('/v1/buddy/warm', {
        body: model ? { model } : {},
        timeoutMs: 120_000,
      });
      return res.ready === true;
    } catch {
      return false;
    }
  }

  /** Runs one of the buddy's tools in Jarvis. Throws with the tool's message on failure. */
  async runTool(
    name: string,
    args: Record<string, unknown>,
    signal?: AbortSignal,
  ): Promise<string> {
    const res = await this.json<{ success: boolean; content: string }>(
      `/v1/buddy/tools/${encodeURIComponent(name)}`,
      { body: { arguments: args }, timeoutMs: 90_000, signal },
    );
    if (!res.success) throw new Error(res.content);
    return res.content;
  }

  stopMusic(): Promise<{ stopped: boolean }> {
    return this.json('/v1/buddy/music/stop', { body: {} });
  }

  musicStatus(): Promise<MusicStatus> {
    return this.json('/v1/buddy/music');
  }

  /** Resolves once it plays, a few seconds later, to what is playing then. */
  playMusic(what: MusicRequest): Promise<MusicStatus> {
    return this.json('/v1/buddy/music/play', { body: what, timeoutMs: 90_000 });
  }

  pauseMusic(): Promise<MusicStatus> {
    return this.json('/v1/buddy/music/pause', { body: {} });
  }

  /** Carries on from a pause, or plays the last track again. */
  resumeMusic(): Promise<MusicStatus> {
    return this.json('/v1/buddy/music/resume', { body: {}, timeoutMs: 90_000 });
  }

  nextMusic(): Promise<MusicStatus> {
    return this.json('/v1/buddy/music/next', { body: {}, timeoutMs: 90_000 });
  }

  async searchMusic(query: string): Promise<MusicMatch[]> {
    const found = await this.json<{ results: MusicMatch[] }>('/v1/buddy/music/search', {
      body: { query },
      timeoutMs: 60_000,
    });
    return found.results;
  }

  /** Songs or playlists on YouTube Music. */
  async findMusic<K extends 'songs' | 'playlists'>(
    query: string,
    kind: K,
  ): Promise<(K extends 'songs' ? Song : PlaylistMatch)[]> {
    const found = await this.json<{ results: (K extends 'songs' ? Song : PlaylistMatch)[] }>(
      '/v1/buddy/music/find',
      { body: { query, kind }, timeoutMs: 60_000 },
    );
    return found.results;
  }

  playlist(link: string): Promise<Playlist> {
    return this.json('/v1/buddy/music/playlist', { body: { link }, timeoutMs: 60_000 });
  }

  playPlaylist(what: PlaylistRequest): Promise<MusicStatus> {
    return this.json('/v1/buddy/music/playlist/play', { body: what, timeoutMs: 90_000 });
  }

  youtubeAccount(): Promise<YouTubeAccount> {
    return this.json('/v1/buddy/music/account');
  }

  /** The address of Google's page, where the user signs in. */
  async youtubeSignIn(): Promise<string> {
    const { url } = await this.json<{ url: string }>('/v1/buddy/music/account/sign-in', {
      body: {},
    });
    return url;
  }

  youtubeSignOut(): Promise<YouTubeAccount> {
    return this.json('/v1/buddy/music/account/sign-out', { body: {} });
  }

  async ownPlaylists(): Promise<OwnPlaylist[]> {
    const found = await this.json<{ results: OwnPlaylist[] }>('/v1/buddy/music/account/playlists', {
      body: {},
      timeoutMs: 60_000,
    });
    return found.results;
  }

  /** Songs in the user's own playlists. */
  async findOwnSongs(query: string): Promise<Song[]> {
    const found = await this.json<{ results: Song[] }>('/v1/buddy/music/account/find', {
      body: { query },
      timeoutMs: 120_000,
    });
    return found.results;
  }

  /** Changes one of the user's playlists on YouTube, and gives it as it is then. */
  changePlaylist({ kind, ...body }: PlaylistChange): Promise<Playlist & OwnPlaylist> {
    return this.json(`/v1/buddy/music/playlist/${kind}`, { body, timeoutMs: 60_000 });
  }

  /** The song before, or the start of this one once it has played for a while. */
  previousMusic(): Promise<MusicStatus> {
    return this.json('/v1/buddy/music/previous', { body: {}, timeoutMs: 90_000 });
  }

  shuffleMusic(shuffle: boolean): Promise<MusicStatus> {
    return this.json('/v1/buddy/music/shuffle', { body: { shuffle } });
  }

  seekMusic(seconds: number): Promise<MusicStatus> {
    return this.json('/v1/buddy/music/seek', { body: { seconds }, timeoutMs: 20_000 });
  }

  /** Plays part of a song with the music paused for it; no page ends the preview. */
  previewMusic(page: string): Promise<MusicStatus> {
    return this.json('/v1/buddy/music/preview', { body: { page }, timeoutMs: 90_000 });
  }

  musicSettings(patch: MusicPatch): Promise<MusicSettings> {
    return this.json('/v1/buddy/music/settings', {
      body: {
        volume: patch.volume,
        default_query: patch.defaultQuery,
        saved: patch.saved,
        moving: patch.moving,
      },
      timeoutMs: 20_000,
    });
  }

  startpageStatus(): Promise<StartpageStatus> {
    return this.json('/v1/buddy/startpage/status');
  }

  async startpageSendCode(email: string): Promise<void> {
    await this.json('/v1/buddy/startpage/send-code', { body: { email } });
  }

  startpageVerify(email: string, code: string): Promise<StartpageStatus> {
    return this.json('/v1/buddy/startpage/verify', { body: { email, code } });
  }

  async startpageSignOut(): Promise<void> {
    await this.json('/v1/buddy/startpage/sign-out', { body: {} });
  }

  /** A word or short phrase: its translation, romanisation and dictionary meanings. */
  translateLookup(text: string, target: string): Promise<LookupResult> {
    return this.json('/v1/translate/lookup', {
      body: { text: text.slice(0, MAX_LOOKUP_CHARS), target },
      timeoutMs: 20_000,
    });
  }

  /** A whole reply, keeping its code and links. */
  translateText(text: string, target: string): Promise<TextResult> {
    return this.json('/v1/translate/text', { body: { text, target }, timeoutMs: 30_000 });
  }
}

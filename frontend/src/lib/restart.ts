import { create } from 'zustand';
import { apiFetch } from './api';

/** What the server says about a restart. */
export interface RestartState {
  /** Different for every start, so a new one means that Jarvis is back. */
  instance: string;
  /** Why Jarvis cannot be restarted from here, or nothing. */
  problem: string;
  /** What is under way, a sentence each. */
  busy: string[];
  /** It restarts once nothing is under way. */
  waiting: boolean;
  restarting: boolean;
  /** Why a restart that was waiting did not happen. */
  error: string;
  /** How long the last start took. */
  start_seconds: number;
  /** Where the server writes its log. */
  log: string;
}

/** A restart that was asked for, as this page follows it. */
export interface Restart {
  phase: 'waiting' | 'restarting' | 'late';
  /** The last answer of the server that is to go. */
  from: RestartState;
  /** When it went, in milliseconds. */
  since: number;
}

const UNREACHABLE = 'Jarvis is not reachable. Check that it is running.';
const ANSWER_MS = 3000;
const CHECK_MS = 1000;

async function request(method: string, when?: 'idle' | 'now'): Promise<RestartState> {
  let response: Response;
  try {
    response = await apiFetch('/v1/server/restart', {
      method,
      cache: 'no-store',
      signal: AbortSignal.timeout(ANSWER_MS),
      ...(when && { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ when }) }),
    });
  } catch {
    throw new Error(UNREACHABLE);
  }
  // The dashboard's own server answers for a Jarvis that is not running.
  if (response.status === 502) throw new Error(UNREACHABLE);
  const body = await response.json().catch(() => null) as (Partial<RestartState> & { detail?: unknown }) | null;
  if (response.ok && typeof body?.instance === 'string') return body as RestartState;
  // A server from before this button answers with the dashboard's page, or "Not Found".
  if (response.ok || response.status === 405 || body?.detail === 'Not Found') {
    throw new Error('This Jarvis was started before it could restart itself. Quit Jarvis and open it again once.');
  }
  throw new Error(typeof body?.detail === 'string' ? body.detail : 'Could not restart Jarvis. Try again.');
}

/** How long a restart may take before the page says that something is wrong. */
export function patience(startSeconds: number): number {
  return Math.min(Math.max(startSeconds * 3, 60), 240) * 1000;
}

/**
 * Where a restart stands after the server was asked again. `answer` is null
 * when it did not answer, which is what happens while it restarts.
 */
export function follow(restart: Restart, answer: RestartState | null, now: number): Restart | 'done' | { stopped: string } {
  if (answer && answer.instance !== restart.from.instance) return 'done';
  if (answer?.waiting) return { phase: 'waiting', from: answer, since: now };
  // Still there and not about to go: it was cancelled in another window, or it failed.
  if (answer && !answer.restarting) return { stopped: answer.error };
  const since = restart.phase === 'waiting' ? now : restart.since;
  return {
    phase: now - since > patience(restart.from.start_seconds) ? 'late' : 'restarting',
    from: answer ?? restart.from,
    since,
  };
}

interface RestartStore {
  restart: Restart | null;
  /** Set while the user is asked, because something is under way. */
  question: RestartState | null;
  /** Between the button and the first answer. */
  asking: boolean;
  /** Why the last restart did not happen. */
  error: string;
  /** Whether the message that Jarvis is not back was closed. */
  hidden: boolean;
  /** How often Jarvis came back; the page starts afresh each time. */
  count: number;
  /** Restarts Jarvis, after a question when something is under way. */
  ask: () => Promise<void>;
  go: (when: 'idle' | 'now') => Promise<void>;
  /** Closes the question, or cancels a restart that is waiting. */
  cancel: () => Promise<void>;
  hide: () => void;
  /** Takes up a restart that was asked for before this page was opened. */
  resume: () => Promise<void>;
}

const words = (error: unknown) => error instanceof Error ? error.message : String(error);

export const useRestart = create<RestartStore>((set, get) => {
  let timer: ReturnType<typeof setTimeout> | undefined;

  const start = (from: RestartState) => {
    set({ restart: { phase: from.waiting ? 'waiting' : 'restarting', from, since: Date.now() }, hidden: false });
    clearTimeout(timer);
    timer = setTimeout(check, CHECK_MS);
  };

  const check = async () => {
    const answer = await request('GET').catch(() => null);
    const { restart, count } = get();
    if (!restart) return;
    const next = follow(restart, answer, Date.now());
    if (next === 'done') return set({ restart: null, count: count + 1 });
    if ('stopped' in next) return set({ restart: null, error: next.stopped });
    set({ restart: next });
    clearTimeout(timer);
    timer = setTimeout(check, CHECK_MS);
  };

  const attempt = async (work: () => Promise<void>) => {
    if (get().asking) return;
    set({ asking: true, error: '' });
    try {
      await work();
    } catch (error) {
      set({ error: words(error) });
    } finally {
      set({ asking: false });
    }
  };

  return {
    restart: null, question: null, asking: false, error: '', hidden: false, count: 0,
    ask: () => attempt(async () => {
      const state = await request('GET');
      if (state.problem) throw new Error(state.problem);
      if (state.waiting || state.restarting) start(state);
      else if (state.busy.length) set({ question: state });
      else start(await request('POST', 'idle'));
    }),
    go: (when) => attempt(async () => {
      set({ question: null });
      start(await request('POST', when));
    }),
    cancel: async () => {
      if (get().question) return set({ question: null });
      await attempt(async () => {
        const state = await request('DELETE');
        // Too late: it is on its way.
        if (state.restarting) return start(state);
        clearTimeout(timer);
        set({ restart: null });
      });
    },
    hide: () => set({ hidden: true }),
    resume: async () => {
      const state = await request('GET').catch(() => null);
      if (state && (state.waiting || state.restarting) && !get().restart) start(state);
    },
  };
});

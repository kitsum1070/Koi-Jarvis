import { getDailyEntries, getDailyReminders, type DailyReminders } from './daily-api';

/** `stale` means the last refresh failed, so `data` is from an earlier one. */
export type FeedState<T> =
  | { state: 'loading' }
  | { state: 'ready'; data: T; stale: boolean }
  | { state: 'error' };
export type ReminderState = FeedState<DailyReminders>;

const POLL_MS = 30_000;
/** Time for the server to show a due reminder before the list is read again. */
const AFTER_DUE_MS = 2_000;
const SENDING_MS = 5_000;
/** The server can be this late with a reminder that another program added. */
const LATE_MS = 60_000;

/** How long to wait before the next refresh: sooner if a reminder comes due. */
export function refreshDelay(current: ReminderState, now = Date.now()): number {
  if (current.state !== 'ready' || current.stale) return POLL_MS;
  const { pending } = current.data;
  const waits = pending.map((item) => {
    const wait = item.due_at * 1000 - now;
    if (item.status === 'sending' || (wait <= 0 && wait > -LATE_MS)) return SENDING_MS;
    return wait > 0 ? wait + AFTER_DUE_MS : POLL_MS;
  });
  return Math.min(POLL_MS, ...waits);
}

export function createReminderFeed(load: () => Promise<DailyReminders> = getDailyReminders) {
  return createFeed(load, refreshDelay);
}

/** The open entries of every list. */
export function createEntryFeed() {
  return createFeed(async () => (await getDailyEntries()).entries, () => POLL_MS);
}

/**
 * Keeps what `load` gives up to date while something is subscribed and the page
 * is visible. A failed refresh keeps the last data instead of removing it.
 */
export function createFeed<T>(load: () => Promise<T>, delay: (current: FeedState<T>) => number) {
  let current: FeedState<T> = { state: 'loading' };
  let latest = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const listeners = new Set<() => void>();

  const schedule = () => {
    clearTimeout(timer);
    if (listeners.size && !document.hidden) timer = setTimeout(() => void refresh(), delay(current));
  };
  const refresh = async (): Promise<void> => {
    const mine = ++latest;
    clearTimeout(timer);
    let next: FeedState<T>;
    try { next = { state: 'ready', data: await load(), stale: false }; }
    catch { next = current.state === 'ready' ? { ...current, stale: true } : { state: 'error' }; }
    // A slow reply must not replace the list a later refresh brought.
    if (mine !== latest) return;
    current = next;
    listeners.forEach((listener) => listener());
    schedule();
  };
  const onVisibility = () => {
    if (document.hidden) clearTimeout(timer);
    else void refresh();
  };
  const onFocus = () => { void refresh(); };

  return {
    get: () => current,
    refresh,
    subscribe(listener: () => void): () => void {
      listeners.add(listener);
      if (listeners.size === 1) {
        window.addEventListener('focus', onFocus);
        document.addEventListener('visibilitychange', onVisibility);
        void refresh();
      }
      return () => {
        listeners.delete(listener);
        if (listeners.size) return;
        clearTimeout(timer);
        window.removeEventListener('focus', onFocus);
        document.removeEventListener('visibilitychange', onVisibility);
      };
    },
  };
}

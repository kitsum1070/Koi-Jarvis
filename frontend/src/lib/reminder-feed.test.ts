import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { DailyReminder, DailyReminders } from './daily-api';
import { createReminderFeed, refreshDelay, type ReminderState } from './reminder-feed';

const NOW = 1_800_000_000_000;

function pending(inSeconds: number, status: DailyReminder['status'] = 'pending'): DailyReminder {
  return { id: 1, text: 'Water the plant', due_at: NOW / 1000 + inSeconds, status, fired_at: null, repeats: null };
}
const list = (...items: DailyReminder[]): DailyReminders => ({ pending: items, recent: [], delivery_running: true });
const ready = (...items: DailyReminder[]): ReminderState => ({ state: 'ready', data: list(...items), stale: false });

describe('refreshDelay', () => {
  it('is 30 seconds with nothing due soon', () => {
    expect(refreshDelay(ready(), NOW)).toBe(30_000);
    expect(refreshDelay(ready(pending(400 * 86400)), NOW)).toBe(30_000);
  });

  it('is just after the next reminder', () => {
    expect(refreshDelay(ready(pending(60), pending(10)), NOW)).toBe(12_000);
  });

  it('is short for a minute after one was due, then not', () => {
    expect(refreshDelay(ready(pending(-10)), NOW)).toBe(5_000);
    expect(refreshDelay(ready(pending(-60)), NOW)).toBe(30_000);
  });

  it('is short while one is being sent', () => {
    expect(refreshDelay(ready(pending(-1, 'sending')), NOW)).toBe(5_000);
  });

  it('is 30 seconds after a failure', () => {
    expect(refreshDelay({ state: 'error' }, NOW)).toBe(30_000);
    expect(refreshDelay({ state: 'ready', data: list(pending(5)), stale: true }, NOW)).toBe(30_000);
  });
});

describe('createReminderFeed', () => {
  const load = vi.fn<() => Promise<DailyReminders>>();
  let page: EventTarget & { hidden: boolean };
  let stop = () => {};

  beforeEach(() => {
    vi.useFakeTimers({ now: NOW });
    page = Object.assign(new EventTarget(), { hidden: false });
    vi.stubGlobal('window', new EventTarget());
    vi.stubGlobal('document', page);
    load.mockReset().mockResolvedValue(list());
  });
  afterEach(() => {
    stop();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  async function start() {
    const feed = createReminderFeed(load);
    const changed = vi.fn();
    stop = feed.subscribe(changed);
    await vi.advanceTimersByTimeAsync(0);
    return { feed, changed };
  }

  it('drops a reminder from the list just after it went off', async () => {
    load.mockResolvedValueOnce(list(pending(10)));
    const { feed } = await start();
    expect(feed.get()).toMatchObject({ data: { pending: [{ id: 1 }] } });
    await vi.advanceTimersByTimeAsync(11_000);
    expect(load).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1_000);
    expect(load).toHaveBeenCalledTimes(2);
    expect(feed.get()).toMatchObject({ data: { pending: [] } });
  });

  it('keeps refreshing every 30 seconds until nothing uses it', async () => {
    await start();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(load).toHaveBeenCalledTimes(3);
    stop();
    window.dispatchEvent(new Event('focus'));
    await vi.advanceTimersByTimeAsync(120_000);
    expect(load).toHaveBeenCalledTimes(3);
  });

  it('waits while the page is hidden and catches up when it is shown', async () => {
    await start();
    page.hidden = true;
    page.dispatchEvent(new Event('visibilitychange'));
    await vi.advanceTimersByTimeAsync(300_000);
    expect(load).toHaveBeenCalledTimes(1);
    page.hidden = false;
    page.dispatchEvent(new Event('visibilitychange'));
    await vi.advanceTimersByTimeAsync(0);
    expect(load).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(load).toHaveBeenCalledTimes(3);
  });

  it('keeps the last list when a refresh fails, then recovers', async () => {
    load.mockResolvedValueOnce(list(pending(3600)));
    const { feed } = await start();
    load.mockRejectedValueOnce(new Error('offline'));
    await vi.advanceTimersByTimeAsync(30_000);
    expect(feed.get()).toMatchObject({ state: 'ready', stale: true, data: { pending: [{ id: 1 }] } });
    await vi.advanceTimersByTimeAsync(30_000);
    expect(feed.get()).toMatchObject({ state: 'ready', stale: false });
  });

  it('reports an error when there is no list to keep', async () => {
    load.mockRejectedValueOnce(new Error('offline'));
    const { feed } = await start();
    expect(feed.get()).toEqual({ state: 'error' });
  });

  it('ignores a slow reply that a later refresh has overtaken', async () => {
    const { feed, changed } = await start();
    changed.mockClear();
    let finishSlow = (_: DailyReminders) => {};
    load.mockImplementationOnce(() => new Promise((resolve) => { finishSlow = resolve; }));
    const slow = feed.refresh();
    load.mockResolvedValueOnce(list(pending(3600)));
    await feed.refresh();
    finishSlow(list());
    await slow;
    expect(changed).toHaveBeenCalledTimes(1);
    expect(feed.get()).toMatchObject({ data: { pending: [{ id: 1 }] } });
  });
});

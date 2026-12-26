import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { DueReminder } from './jarvis/client';

const files = vi.hoisted(() => new Map<string, string>());
vi.mock('electron', () => ({ app: { getPath: () => 'profile' } }));
vi.mock('node:fs', () => ({
  readFileSync: (path: string) => files.get(path),
  rmSync: (path: string) => files.delete(path),
  writeFileSync: (path: string, text: string) => files.set(path, text),
}));

const h = vi.hoisted(() => ({
  send: vi.fn(),
  summon: vi.fn(),
  snooze: vi.fn(async (_id: number, dueAt: number, _text: string) => dueAt),
}));
vi.mock('./ui', () => ({ sendReminders: h.send, sendMood: vi.fn() }));
vi.mock('./buddyWindow', () => ({ summon: h.summon }));
vi.mock('./context', () => ({ jarvis: { snoozeReminder: h.snooze } }));

beforeEach(() => {
  vi.clearAllMocks();
  vi.resetModules();
});

const texts = (list: { text: string }[]) => list.map((r) => r.text);
const due = (text: string, more: Partial<DueReminder> = {}): DueReminder => ({
  id: null,
  origin: null,
  text,
  note: '',
  ...more,
});

describe('reminders that are due', () => {
  it('keeps every one that comes due, newest first, and tells her page each time', async () => {
    const { addReminder, waitingReminders } = await import('./reminders');
    addReminder(due('Take the bins out', { note: 'Due 16:30' }));
    addReminder(due('Call the dentist', { id: 7, origin: 7, note: 'Due 16:30' }));
    expect(waitingReminders()).toEqual([
      { id: 2, text: 'Call the dentist', note: 'Due 16:30', canSnooze: true },
      { id: 1, text: 'Take the bins out', note: 'Due 16:30', canSnooze: false },
    ]);
    expect(h.send).toHaveBeenCalledTimes(2);
    expect(h.send).toHaveBeenLastCalledWith(waitingReminders());
  });

  it('passes them on to the Koi that takes her place, once', async () => {
    const old = await import('./reminders');
    old.addReminder(due('Take the bins out', { note: 'Due 16:30' }));
    old.addReminder(due('Call the dentist', { id: 7, origin: 7 }));
    old.handOverReminders();
    vi.resetModules();
    const next = await import('./reminders');
    next.takeOverReminders();
    expect(next.waitingReminders()).toEqual(old.waitingReminders());
    expect(files.size).toBe(0);
    next.takeOverReminders();
    expect(next.waitingReminders()).toHaveLength(2);
  });

  it('drops only the one dismissed, even when two say the same', async () => {
    const { addReminder, dismissReminder, waitingReminders } = await import('./reminders');
    for (const text of ['Drink water', 'Drink water', 'Stand up']) addReminder(due(text));
    dismissReminder(2);
    dismissReminder(2);
    dismissReminder('1');
    expect(texts(waitingReminders())).toEqual(['Stand up', 'Drink water']);
    expect(h.send).toHaveBeenLastCalledWith(waitingReminders());
    addReminder(due('Lock the door'));
    expect(waitingReminders()[0]!.id).toBe(4);
  });

  it('keeps one morning summary, which cannot be snoozed', async () => {
    const { addReminder, waitingReminders } = await import('./reminders');
    addReminder(due('Yesterday', { origin: -1, summary: true }));
    addReminder(due('Today', { origin: -1, summary: true }));
    expect(waitingReminders()).toEqual([
      { id: 2, text: 'Today', note: '', canSnooze: false, summary: true },
    ]);
  });

  it('keeps only the latest time of a repeating reminder', async () => {
    const { addReminder, waitingReminders } = await import('./reminders');
    addReminder(due('Pills', { id: 3, origin: 3, note: 'Due 08:00' }));
    addReminder(due('Call mum', { id: 4, origin: 4 }));
    addReminder(due('Pills', { id: 9, origin: 3, note: 'Due 09:00' }));
    expect(texts(waitingReminders())).toEqual(['Pills', 'Call mum']);
    expect(waitingReminders()[0]!.note).toBe('Due 09:00');
  });
});

describe('several that were missed', () => {
  it('come as one, which cannot be snoozed', async () => {
    const { addReminder, waitingReminders } = await import('./reminders');
    addReminder(due('3 reminders were missed.', { note: 'rent, mum, plants', missed: 3 }));
    expect(waitingReminders()).toEqual([
      {
        id: 1,
        text: '3 reminders were missed.',
        note: 'rent, mum, plants',
        canSnooze: false,
        missed: true,
      },
    ]);
  });
});

describe('one that comes due', () => {
  it('brings her forward without taking the keyboard', async () => {
    const { showReminder, waitingReminders } = await import('./reminders');
    showReminder(due('Call the dentist'));
    expect(h.summon.mock.calls).toEqual([[false]]);
    expect(texts(waitingReminders())).toEqual(['Call the dentist']);
  });
});

describe('snoozing', () => {
  it('lets go of one that was snoozed somewhere else, and only that one', async () => {
    const { addReminder, snoozedElsewhere, waitingReminders } = await import('./reminders');
    addReminder(due('Call the dentist', { id: 41, origin: 41 }));
    addReminder(due('Take the bins out', { id: 42, origin: 42 }));
    snoozedElsewhere(41);
    expect(texts(waitingReminders())).toEqual(['Take the bins out']);
    expect(h.send).toHaveBeenLastCalledWith(waitingReminders());
    h.send.mockClear();
    snoozedElsewhere(41);
    expect(h.send).not.toHaveBeenCalled();
  });

  it('leaves the bubble to the page while snoozing here, whichever answer comes first', async () => {
    const { addReminder, snoozedElsewhere, snoozeReminder } = await import('./reminders');
    addReminder(due('Call the dentist', { id: 41, origin: 41 }));
    h.send.mockClear();
    h.snooze.mockImplementationOnce(async (_id, dueAt) => {
      snoozedElsewhere(41);
      return dueAt;
    });
    expect(await snoozeReminder(1, '10m')).toMatch('Snoozed until');
    snoozedElsewhere(41);
    expect(h.send).not.toHaveBeenCalled();
  });

  it('sets the reminder again in Jarvis by its number there, then drops it here', async () => {
    vi.useFakeTimers({ now: new Date(2026, 11, 22, 16, 30) });
    try {
      const { addReminder, snoozeReminder, waitingReminders } = await import('./reminders');
      addReminder(due('Call the dentist', { id: 41, origin: 41 }));
      expect(await snoozeReminder(1, '10m')).toBe('Snoozed until 16:40.');
      const until = new Date(2026, 11, 22, 16, 40).getTime();
      expect(h.snooze).toHaveBeenCalledWith(41, until, 'Call the dentist');
      expect(waitingReminders()).toEqual([]);
      await expect(snoozeReminder(1, '10m')).rejects.toThrow('can no longer be snoozed');
      expect(h.snooze).toHaveBeenCalledOnce();
    } finally {
      vi.useRealTimers();
    }
  });

  it('keeps the reminder when Jarvis cannot do it, or the time is not one offered', async () => {
    const { addReminder, snoozeReminder, waitingReminders } = await import('./reminders');
    addReminder(due('Call the dentist', { id: 41 }));
    addReminder(due('From an older Jarvis'));
    h.snooze.mockRejectedValueOnce(new Error('Reminder not found.'));
    await expect(snoozeReminder(1, '1h')).rejects.toThrow('Reminder not found.');
    await expect(snoozeReminder(1, 'next year')).rejects.toThrow('can no longer be snoozed');
    await expect(snoozeReminder(2, '1h')).rejects.toThrow('can no longer be snoozed');
    expect(waitingReminders()).toHaveLength(2);
  });
});

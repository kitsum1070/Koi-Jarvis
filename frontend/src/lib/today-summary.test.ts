import { beforeEach, describe, expect, it, vi } from 'vitest';
import { dueLines, eventLines, saveSummarySettings, summaryFeed, summaryWasOn, type SummaryEvent } from './today-summary';

const NOW = new Date('2026-12-22T10:30:00');
const event = (title: string, start: string, end: string, more: Partial<SummaryEvent> = {}): SummaryEvent =>
  ({ id: title, title, place: '', start: `2026-12-22T${start}`, end: `2026-12-22T${end}`, all_day: false, ...more });
const clock = (time: string) => new Date(`2026-12-22T${time}`).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });

describe('eventLines', () => {
  it('drops what is over and names the time that matters', () => {
    const lines = eventLines([
      event('Holiday', '00:00:00', '23:59:59', { all_day: true }),
      event('Breakfast', '08:00:00', '09:00:00'),
      event('Lecture', '10:00:00', '11:00:00', { place: 'LT 20' }),
      event('Starting now', '10:30:00', '10:30:00'),
      event('Seminar', '14:00:00', '15:00:00', { place: 'https://meet.example/x' }),
    ], NOW);
    expect(lines.map(({ label, text, note }) => [label, text, note])).toEqual([
      ['All day', 'Holiday', ''],
      [`Until ${clock('11:00:00')}`, 'Lecture', 'LT 20'],
      [clock('10:30:00'), 'Starting now', ''],
      [clock('14:00:00'), 'Seminar', ''],
    ]);
  });
});

it('lists what is due today before what is overdue', () => {
  const lines = dueLines([
    { id: 1, title: 'Pay rent', list: null, due_on: '2026-12-18' },
    { id: 2, title: 'Essay', list: 'uni', due_on: '2026-12-22' },
  ], '2026-12-22');
  expect(lines.map(({ label, text, note }) => [label, text, note])).toEqual([['Due today', 'Essay', 'uni'], ['Overdue', 'Pay rent', '']]);
});

describe('requests', () => {
  const fetchMock = vi.fn();
  const stored = new Map<string, string>();
  beforeEach(() => {
    stored.clear();
    vi.stubGlobal('fetch', fetchMock.mockReset());
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => stored.get(key) ?? null,
      setItem: (key: string, value: string) => stored.set(key, value),
      removeItem: (key: string) => stored.delete(key),
    });
  });
  const answer = (body: unknown, status = 200) => fetchMock.mockResolvedValue(new Response(JSON.stringify(body), { status }));

  it('remembers whether it is on', async () => {
    answer({ enabled: true });
    await summaryFeed.refresh();
    expect(summaryWasOn()).toBe(true);
    answer({ enabled: false });
    await summaryFeed.refresh();
    expect(summaryWasOn()).toBe(false);
    expect(summaryFeed.get()).toEqual({ state: 'ready', data: { enabled: false }, stale: false });
  });

  it('sends only the change and passes on why it was refused', async () => {
    answer({ detail: 'No place called Blorp was found.' }, 422);
    await expect(saveSummarySettings({ place: 'Blorp' })).rejects.toThrow('No place called Blorp was found.');
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ place: 'Blorp' });
    answer({}, 404);
    await expect(saveSummarySettings({ enabled: true })).rejects.toThrow('Restart Jarvis');
    fetchMock.mockRejectedValue(new TypeError());
    await expect(saveSummarySettings({ enabled: true })).rejects.toThrow('not reachable');
  });
});

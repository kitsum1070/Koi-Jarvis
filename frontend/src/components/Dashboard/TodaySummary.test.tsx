import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { SummaryFacts, SummarySettings } from '../../lib/today-summary';
import type { FeedState } from '../../lib/reminder-feed';
import type { Summary } from '../../lib/today-summary';

const feed = vi.hoisted(() => ({ state: { state: 'loading' } as unknown, wasOn: false }));
vi.mock('../../lib/today-summary', async (original) => ({
  ...await original<typeof import('../../lib/today-summary')>(),
  summaryFeed: { get: () => feed.state, subscribe: () => () => {}, refresh: vi.fn() },
  summaryWasOn: () => feed.wasOn,
}));

import { SummaryContent, TodaySummary } from './TodaySummary';
import { MorningSummaryView } from '../Settings/MorningSummary';

const NOW = new Date('2026-12-22T08:30:00');
function facts(change: { [K in 'events' | 'due' | 'weather']?: Partial<SummaryFacts[K]> } = {}): SummaryFacts {
  return {
    enabled: true, day: '2026-12-22',
    events: { state: 'ok', items: [], missing: [], earlier: 0, ...change.events },
    due: { state: 'ok', items: [], ...change.due },
    weather: { state: 'ok', place: 'Bristol', text: 'Overcast, 6 to 11°C', ...change.weather },
  };
}
const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').replace(/&#x27;/g, "'").trim();
const content = (shown: SummaryFacts, withDue = true) =>
  text(renderToStaticMarkup(<MemoryRouter><SummaryContent facts={shown} withDue={withDue} now={NOW} /></MemoryRouter>));
const lecture = (n: number) => ({ id: `${n}`, title: `Lecture ${n}`, place: '', start: '2026-12-22T10:00:00', end: '2026-12-22T11:00:00', all_day: false });
const task = (id: number, due_on = '2026-12-22') => ({ id, title: `Task ${id}`, list: null, due_on });

describe('what it says', () => {
  it('calls the day empty only when the calendar was read', () => {
    expect(content(facts())).toBe('Bristol Overcast, 6 to 11°C Nothing in your calendar today, and nothing due.');
    expect(content(facts({ events: { earlier: 2 } }))).toContain('Nothing more in your calendar today');
    expect(content(facts({ events: { state: 'off' } }))).toBe('Bristol Overcast, 6 to 11°C');
    expect(content(facts({ events: { state: 'failed' } }))).toContain('Google Calendar could not be read. Check the connection');
    const partly = content(facts({ events: { missing: ['Uni'] } }));
    expect(partly).toContain('Could not read Uni in Google Calendar.');
    expect(partly).not.toContain('Nothing');
  });

  it('does not claim that nothing is due when the lists were not read, or are shown beside it', () => {
    expect(content(facts({ due: { state: 'failed' } }))).toContain('today. Your lists could not be read.');
    expect(content(facts(), false)).toContain('Nothing in your calendar today.');
    expect(content(facts({ due: { items: [task(1)] } }), false)).not.toContain('Task 1');
  });

  it('shortens a full day and says how much is left', () => {
    const full = facts({ events: { items: [1, 2, 3, 4, 5, 6, 7].map(lecture) }, due: { items: [1, 2, 3, 4, 5].map((n) => task(n)) } });
    expect(content(full)).toMatch(/Lecture 4 and 3 more in your calendar .*Task 3 2 more due/);
    expect(content(full, false)).toContain('Lecture 6 and 1 more in your calendar');
  });

  it('says when there is no forecast', () => {
    expect(content(facts({ weather: { state: 'failed', text: '' } }))).toContain('The weather could not be fetched.');
    expect(content(facts({ weather: { state: 'unknown_place', place: 'Blorp', text: '' } }))).toContain('No forecast was found for Blorp. Change the town');
  });

  it('explains itself while nothing is set up', () => {
    const bare = { events: { state: 'off' }, weather: { state: 'no_place' } } as const;
    expect(content(facts(bare))).toBe('Nothing due today. To see events and the weather here, connect your calendar or add your town .');
    expect(content(facts({ ...bare, due: { items: [task(1)] } }))).toBe('Due today Task 1');
  });
});

describe('whether it shows', () => {
  const page = (state: FeedState<Summary>, wasOn = false) => {
    Object.assign(feed, { state, wasOn });
    return renderToStaticMarkup(<MemoryRouter><TodaySummary /></MemoryRouter>);
  };
  beforeEach(() => { vi.useFakeTimers({ now: NOW }); });
  afterEach(() => { vi.useRealTimers(); });
  it('does not show yesterday as today', () => {
    const state = { state: 'ready', data: facts(), stale: true } as const;
    expect(page(state)).toContain('Overcast');
    vi.setSystemTime(new Date('2026-12-23T08:30:00'));
    expect(page(state)).toBe('');
  });
  it('takes no space unless it is on', () => {
    expect(page({ state: 'ready', data: { enabled: false }, stale: false })).toBe('');
    expect(page({ state: 'error' }, true)).toBe('');
    expect(page({ state: 'loading' })).toBe('');
    expect(page({ state: 'loading' }, true)).toContain('Loading today');
    expect(page({ state: 'ready', data: facts(), stale: false })).toContain('Overcast');
  });
});

describe('its settings', () => {
  const settings: SummarySettings = { enabled: false, in_koi: true, place: '', calendar_connected: false };
  const view = (change: Partial<SummarySettings>, props: Partial<Parameters<typeof MorningSummaryView>[0]> = {}) => renderToStaticMarkup(
    <MemoryRouter><MorningSummaryView settings={{ ...settings, ...change }} error="" saving={null} onRetry={vi.fn()} onChange={vi.fn()} {...props} /></MemoryRouter>);

  it('is one switch until it is on', () => {
    expect(view({}).match(/role="switch"/g)).toHaveLength(1);
    expect(view({})).toContain('aria-checked="false"');
    expect(view({ enabled: true }).match(/role="switch"/g)).toHaveLength(2);
    expect(view({}, { saving: { enabled: true } })).toContain('Koi shows it too');
  });

  it('shows what is connected and which town was found', () => {
    expect(view({ enabled: true })).toMatch(/href="\/data-sources"[^>]*>Connect</);
    expect(view({ enabled: true, calendar_connected: true })).toContain('Connected');
    expect(view({ enabled: true, place: 'Bristol', found: 'Bristol, England, United Kingdom' })).toContain('Showing Bristol, England, United Kingdom.');
  });

  it('offers to try again when it could not be loaded', () => {
    const html = view({}, { settings: null, error: 'Jarvis is not reachable.' });
    expect(html).toMatch(/role="alert"[^>]*>Jarvis is not reachable\.[\s\S]*Try again/);
  });
});

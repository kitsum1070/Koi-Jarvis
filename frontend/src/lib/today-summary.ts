import { apiFetch } from './api';
import { createFeed } from './reminder-feed';

export interface SummaryEvent {
  id: string;
  title: string;
  place: string;
  /** Local times without a zone, such as "2026-12-22T10:00:00". */
  start: string;
  end: string;
  all_day: boolean;
}
export interface SummaryDue { id: number; title: string; list: string | null; due_on: string }
export interface SummaryFacts {
  enabled: true;
  day: string;
  events: {
    /** "off" when Google Calendar is not connected. */
    state: 'ok' | 'off' | 'failed';
    items: SummaryEvent[];
    /** Calendars that could not be read. */
    missing: string[];
    /** How many events of today are over. */
    earlier: number;
  };
  due: { state: 'ok' | 'failed'; items: SummaryDue[] };
  weather: { state: 'ok' | 'no_place' | 'unknown_place' | 'failed'; place: string; text: string };
}
export type Summary = SummaryFacts | { enabled: false };

export interface SummarySettings {
  enabled: boolean;
  in_koi: boolean;
  place: string;
  calendar_connected: boolean;
  /** The place a town that was just saved was taken for. */
  found?: string | null;
}

async function request<T>(path: string, body?: Partial<SummarySettings>): Promise<T> {
  let response: Response;
  try {
    response = await apiFetch('/v1/daily/summary' + path, body === undefined ? {} : {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
  } catch {
    throw new Error('Jarvis is not reachable. Check that it is running.');
  }
  if (!response.ok) {
    if (response.status === 404 || response.status === 405) throw new Error('Restart Jarvis to use the morning summary.');
    const answer = await response.json().catch(() => null) as { detail?: unknown } | null;
    throw new Error(typeof answer?.detail === 'string' ? answer.detail : 'Could not save. Try again.');
  }
  return response.json() as Promise<T>;
}
export const fetchSummarySettings = () => request<SummarySettings>('/settings');
export const saveSummarySettings = (change: Partial<Pick<SummarySettings, 'enabled' | 'in_koi' | 'place'>>) =>
  request<SummarySettings>('/settings', change);

const REFRESH_MS = 5 * 60_000;
const ON_KEY = 'openjarvis-morning-summary';

/** Whether it was on when last seen, so that its space can be kept while it loads. */
export function summaryWasOn(): boolean {
  try { return localStorage.getItem(ON_KEY) === '1'; } catch { return false; }
}
function rememberOn(on: boolean): void {
  try {
    if (on) localStorage.setItem(ON_KEY, '1');
    else localStorage.removeItem(ON_KEY);
  } catch { /* It only decides whether a placeholder shows. */ }
}

/** One for the whole app, so going from Chat to the Dashboard shows it at once. */
export const summaryFeed = createFeed(async () => {
  const summary = await request<Summary>('');
  rememberOn(summary.enabled);
  return summary;
}, () => REFRESH_MS);

/** Whether it is about another day: the page stayed open overnight and Jarvis has not answered since. */
export const isOutdated = (facts: SummaryFacts, now = new Date()) =>
  new Date(`${facts.day}T00:00`).toDateString() !== now.toDateString();

export interface SummaryLine { key: string; label: string; text: string; note?: string }

const clock = (moment: Date) => moment.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });

/** The events not over by `now`, each by its start: "10:00", "Until 11:00" once it has started, or "All day". */
export function eventLines(events: SummaryEvent[], now = new Date()): SummaryLine[] {
  return events
    .filter((event) => new Date(event.end) > now || new Date(event.start) >= now)
    .map((event) => {
      const [start, end] = [new Date(event.start), new Date(event.end)];
      const label = event.all_day ? 'All day'
        : start < now ? `Until ${clock(end)}`
        : clock(start);
      return { key: `${event.id} ${event.start}`, label, text: event.title, note: event.place.includes('://') ? '' : event.place };
    });
}

/** What is due today, then what is overdue. */
export function dueLines(due: SummaryDue[], day: string): SummaryLine[] {
  const line = (label: string) => (item: SummaryDue) => ({ key: `due ${item.id}`, label, text: item.title, note: item.list ?? '' });
  return [
    ...due.filter((item) => item.due_on === day).map(line('Due today')),
    ...due.filter((item) => item.due_on < day).map(line('Overdue')),
  ];
}

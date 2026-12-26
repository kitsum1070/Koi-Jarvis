import { apiFetch } from './api';

export interface DailyReminder {
  id: number;
  text: string;
  due_at: number;
  status: 'pending' | 'sending' | 'done' | 'cancelled' | 'missed';
  fired_at: number | null;
  /** "every weekday", or null for a reminder that goes off once. */
  repeats: string | null;
}
export interface DailyReminders {
  pending: DailyReminder[];
  recent: DailyReminder[];
  /** How many were found missed in the last day. Not sent by an older server. */
  missed?: number;
  delivery_running: boolean;
}
export interface DailyEntry {
  id: number;
  title: string;
  list: string | null;
  kind: 'task' | 'item';
  /** A day such as "2027-01-14". Missing from a server older than due dates. */
  due_on?: string | null;
}

async function request<T>(path: string, body?: unknown): Promise<T> {
  const response = await apiFetch('/v1/daily' + path, body === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => null) as { detail?: string } | null;
    throw new Error(detail?.detail || 'Could not reach this feature. Try again.');
  }
  return response.json() as Promise<T>;
}
export const getDailyReminders = () => request<DailyReminders>('/reminders');
export const getDailyEntries = () => request<{ entries: DailyEntry[] }>('/lists');
export const cancelDailyReminder = (id: number) => request('/reminders/' + id + '/cancel', {});
export const stopRepeatingReminder = (id: number) => request('/reminders/' + id + '/stop-repeating', {});
export const createLaterReminder = (id: number, dueAt: number) => request<DailyReminder>('/reminders/' + id + '/later', { due_at: dueAt });
export const setEntryDone = (id: number, done: boolean) => request('/lists/' + id + '/state', { done });
export const setEntryDue = (id: number, dueOn: string | null) => request('/lists/' + id + '/due', { due_on: dueOn });
/** The times offered for showing a reminder again. */
export function snoozeTimes(now = new Date()): { label: string; dueAt: number }[] {
  const inMinutes = (minutes: number) => now.getTime() / 1000 + minutes * 60;
  const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 9);
  return [
    { label: 'In 10 minutes', dueAt: inMinutes(10) },
    { label: 'In 1 hour', dueAt: inMinutes(60) },
    { label: 'Tomorrow at 9:00', dueAt: tomorrow.getTime() / 1000 },
  ];
}
/** "Thu 14 Jan", in the order the browser uses, with the year if it is not this one. */
function shortDate(day: Date, now: Date): string {
  return day.toLocaleDateString(undefined, {
    weekday: 'short', month: 'short', day: 'numeric',
    year: day.getFullYear() === now.getFullYear() ? undefined : 'numeric',
  });
}
/** "Due today", "Due Thu 14 Jan" or "Overdue, Fri 18 Dec" for a day such as "2027-01-14". */
export function dueLabel(dueOn: string, now = new Date()): { text: string; overdue: boolean } {
  const [year, month, date] = dueOn.split('-').map(Number);
  const due = new Date(year, month - 1, date);
  const day = (offset: number) => new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset).getTime();
  if (due.getTime() < day(0)) return { text: `Overdue, ${shortDate(due, now)}`, overdue: true };
  const near = due.getTime() === day(0) ? 'today' : due.getTime() === day(1) ? 'tomorrow' : null;
  return { text: `Due ${near ?? shortDate(due, now)}`, overdue: false };
}
/** "Today, 14:30", "Tomorrow, 09:00", or the date for anything further away, with the year if it is not this one. */
export function reminderTime(seconds: number, now = new Date()): string {
  const due = new Date(seconds * 1000);
  const time = due.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
  const day = (offset: number) => new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset).toDateString();
  const near = [['Today', 0], ['Tomorrow', 1], ['Yesterday', -1]] as const;
  const name = near.find(([, offset]) => day(offset) === due.toDateString())?.[0]
    ?? shortDate(due, now);
  return `${name}, ${time}`;
}

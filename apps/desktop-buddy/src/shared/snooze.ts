/** The times offered for showing a reminder again; the same three as on the dashboard. */

export interface SnoozeChoice {
  id: string;
  /** On the button, after the word "Snooze". */
  label: string;
  /** In full, for the tooltip and screen readers. */
  title: string;
  until: (now: Date) => Date;
}

const inMinutes = (minutes: number) => (now: Date) => new Date(now.getTime() + minutes * 60_000);

export const SNOOZE_CHOICES: SnoozeChoice[] = [
  { id: '10m', label: '10 min', title: 'Snooze for 10 minutes', until: inMinutes(10) },
  { id: '1h', label: '1 hour', title: 'Snooze for 1 hour', until: inMinutes(60) },
  {
    id: 'tomorrow',
    label: 'Tomorrow',
    title: 'Snooze until tomorrow at 9:00',
    until: (now) => new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 9),
  },
];

/** "Snoozed until 16:40.", or with "tomorrow" when that is on the next day. */
export function snoozedText(due: Date, now: Date): string {
  const two = (n: number) => String(n).padStart(2, '0');
  const time = `${two(due.getHours())}:${two(due.getMinutes())}`;
  return `Snoozed until ${due.toDateString() === now.toDateString() ? '' : 'tomorrow at '}${time}.`;
}

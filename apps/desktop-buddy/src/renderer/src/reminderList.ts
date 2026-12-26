/**
 * Which of the reminders waiting to be dismissed her bubble shows. One shows at a
 * time, the newest first. A reply comes before any of them (see Buddy.tsx).
 */
import type { ReplyEvent, WaitingReminder } from '@shared/types';

export interface ReminderList {
  /** Newest first. */
  waiting: WaitingReminder[];
  /** The one picked with Next, or held while in use; null shows the newest. */
  picked: number | null;
}

export const NO_REMINDERS: ReminderList = { waiting: [], picked: null };

/** The reminder on show and its place in the list, or null when none is waiting. */
export function shownReminder({
  waiting,
  picked,
}: ReminderList): { reminder: WaitingReminder; place: number } | null {
  const at = Math.max(
    0,
    waiting.findIndex((r) => r.id === picked),
  );
  const reminder = waiting[at];
  return reminder ? { reminder, place: at + 1 } : null;
}

/**
 * The list after the main process sent a new one. A reminder that has just come due
 * shows at once, unless the one on show is `inUse`: under the pointer, holding the
 * keyboard or being translated. Then only the count changes, so a click on Dismiss
 * cannot land on a reminder nobody has read.
 */
export function receiveReminders(
  list: ReminderList,
  waiting: WaitingReminder[],
  inUse: boolean,
): ReminderList {
  const arrived = (waiting[0]?.id ?? 0) > (list.waiting[0]?.id ?? 0);
  if (!arrived) return { ...list, waiting };
  return { waiting, picked: inUse ? (shownReminder(list)?.reminder.id ?? null) : null };
}

/** Moves on to the next older reminder, and from the oldest back to the newest. */
export function nextReminder(list: ReminderList): ReminderList {
  const shown = shownReminder(list);
  if (!shown) return list;
  return { ...list, picked: list.waiting[shown.place % list.waiting.length]!.id };
}

/** Without the dismissed one; the newest of the rest shows next. */
export function withoutReminder(list: ReminderList, id: number): ReminderList {
  return { waiting: list.waiting.filter((r) => r.id !== id), picked: null };
}

/** What her bubble says for a reminder. */
export function reminderReply(reminder: WaitingReminder): ReplyEvent {
  const text = reminder.missed || reminder.summary ? reminder.text : `Reminder: ${reminder.text}`;
  return { text, note: reminder.note || undefined };
}

/** The button on a reply that is covering reminders. */
export function showRemindersLabel(count: number): string {
  return count === 1 ? 'Show reminder' : `Show ${count} reminders`;
}

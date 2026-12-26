import { describe, expect, it } from 'vitest';
import type { WaitingReminder } from '@shared/types';
import {
  NO_REMINDERS,
  nextReminder,
  receiveReminders,
  reminderReply,
  shownReminder,
  showRemindersLabel,
  withoutReminder,
  type ReminderList,
} from './reminderList';

const bins: WaitingReminder = {
  id: 1,
  text: 'Take the bins out',
  note: 'Due 16:30',
  canSnooze: true,
};
const dentist: WaitingReminder = {
  id: 2,
  text: 'Call the dentist',
  note: 'Due 16:30',
  canSnooze: true,
};
const oven: WaitingReminder = { id: 3, text: 'Turn the oven off', note: '', canSnooze: true };

const showing = (list: ReminderList) => {
  const shown = shownReminder(list);
  return shown && `${shown.reminder.text}, ${shown.place} of ${list.waiting.length}`;
};
const two = receiveReminders(NO_REMINDERS, [dentist, bins], false);

describe('reminders in her bubble', () => {
  it('shows nothing while none is waiting', () => {
    expect(shownReminder(NO_REMINDERS)).toBeNull();
    expect(nextReminder(NO_REMINDERS)).toBe(NO_REMINDERS);
  });

  it('shows the newest of two due together, with a count, and Next goes round them', () => {
    expect(showing(two)).toBe('Call the dentist, 1 of 2');
    const next = nextReminder(two);
    expect(showing(next)).toBe('Take the bins out, 2 of 2');
    expect(showing(nextReminder(next))).toBe('Call the dentist, 1 of 2');
  });

  it('shows the others once one is dismissed', () => {
    const left = withoutReminder(two, dentist.id);
    expect(showing(left)).toBe('Take the bins out, 1 of 1');
    expect(shownReminder(withoutReminder(left, bins.id))).toBeNull();
  });

  it('shows one that comes due at once, also after Next', () => {
    const older = nextReminder(two);
    expect(showing(receiveReminders(older, [oven, dentist, bins], false))).toBe(
      'Turn the oven off, 1 of 3',
    );
  });

  it('does not swap the reminder in use for one that comes due, then shows that one', () => {
    const held = receiveReminders(two, [oven, dentist, bins], true);
    expect(showing(held)).toBe('Call the dentist, 2 of 3');
    expect(showing(withoutReminder(held, dentist.id))).toBe('Turn the oven off, 1 of 2');
  });

  it('stays where it is when the list only got shorter', () => {
    const older = nextReminder(two);
    expect(showing(receiveReminders(older, [bins], false))).toBe('Take the bins out, 1 of 1');
    expect(showing(receiveReminders(older, [dentist, bins], false))).toBe(
      'Take the bins out, 2 of 2',
    );
  });

  it('says when it was due, if Jarvis sent that', () => {
    expect(reminderReply(bins)).toEqual({ text: 'Reminder: Take the bins out', note: 'Due 16:30' });
    expect(reminderReply(oven).note).toBeUndefined();
    expect(reminderReply({ ...oven, text: '2 were missed.', missed: true }).text).toBe(
      '2 were missed.',
    );
  });

  it('counts the reminders a reply is covering', () => {
    expect(showRemindersLabel(1)).toBe('Show reminder');
    expect(showRemindersLabel(3)).toBe('Show 3 reminders');
  });
});

import { describe, expect, it } from 'vitest';
import { SNOOZE_CHOICES, snoozedText } from './snooze';

describe('snoozing a reminder', () => {
  it('offers ten minutes, an hour and nine the next morning', () => {
    const now = new Date(2026, 11, 31, 23, 55);
    expect(SNOOZE_CHOICES.map((c) => c.until(now))).toEqual([
      new Date(2027, 0, 1, 0, 5),
      new Date(2027, 0, 1, 0, 55),
      new Date(2027, 0, 1, 9, 0),
    ]);
  });

  it('says when it comes back, and that it is tomorrow when it is', () => {
    const now = new Date(2026, 11, 22, 16, 30);
    expect(snoozedText(new Date(2026, 11, 22, 16, 40), now)).toBe('Snoozed until 16:40.');
    expect(snoozedText(new Date(2026, 11, 23, 9, 0), now)).toBe('Snoozed until tomorrow at 09:00.');
  });
});

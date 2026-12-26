import { describe, expect, it } from 'vitest';
import { dueLabel, reminderTime, snoozeTimes } from './daily-api';

it('offers three times for showing a reminder again', () => {
  // The day the clocks change in most places must not move 9:00.
  for (const now of [new Date(2026, 11, 31, 23, 30), new Date(2027, 2, 27, 23, 55)]) {
    const [soon, hour, tomorrow] = snoozeTimes(now).map(({ dueAt }) => dueAt);
    expect([soon, hour]).toEqual([now.getTime() / 1000 + 600, now.getTime() / 1000 + 3600]);
    expect(new Date(tomorrow * 1000)).toEqual(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 9));
  }
});

describe('reminderTime', () => {
  const now = new Date(2026, 11, 31, 23, 30);
  const at = (day: number, month = 11, year = 2026) => new Date(year, month, day, 9, 5).getTime() / 1000;

  it('names the days around today, across a year end', () => {
    expect(reminderTime(at(31), now)).toMatch(/^Today, /);
    expect(reminderTime(at(1, 0, 2027), now)).toMatch(/^Tomorrow, /);
    expect(reminderTime(at(30), now)).toMatch(/^Yesterday, /);
  });

  it('gives the date for anything further away', () => {
    expect(reminderTime(at(20), now)).not.toMatch(/Today|Tomorrow|Yesterday/);
    expect(reminderTime(at(20), now)).toContain('20');
    expect(reminderTime(at(20), now)).not.toContain('2026');
    expect(reminderTime(at(20, 1, 2027), now)).toContain('2027');
  });
});

describe('dueLabel', () => {
  const now = new Date(2026, 11, 31, 23, 30);

  it('names today and tomorrow, across a year end', () => {
    expect(dueLabel('2026-12-31', now)).toEqual({ text: 'Due today', overdue: false });
    expect(dueLabel('2027-01-01', now)).toEqual({ text: 'Due tomorrow', overdue: false });
  });

  it('gives the date for later days, with the year if it is not this one', () => {
    expect(dueLabel('2027-01-14', now).text).toMatch(/^Due .*14.*2027|^Due .*2027.*14/);
    expect(dueLabel('2026-12-31', new Date(2026, 11, 1)).text).not.toContain('2026');
  });

  it('says when it is overdue', () => {
    const late = dueLabel('2026-12-30', now);
    expect(late.overdue).toBe(true);
    expect(late.text).toMatch(/^Overdue, .*30/);
  });

  it('counts days, not hours, when the clocks change', () => {
    expect(dueLabel('2027-03-29', new Date(2027, 2, 28, 0, 30)).text).toBe('Due tomorrow');
    expect(dueLabel('2027-11-01', new Date(2027, 9, 31, 0, 30)).text).toBe('Due tomorrow');
  });
});

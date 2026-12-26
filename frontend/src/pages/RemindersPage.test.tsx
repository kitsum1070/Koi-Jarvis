import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { describe, expect, it, vi } from 'vitest';
import type { DailyReminder } from '../lib/daily-api';

const recent = vi.hoisted(() => [] as DailyReminder[]);
const pending = vi.hoisted(() => [] as DailyReminder[]);
const feed = vi.hoisted(() => ({ stale: false }));
vi.mock('../hooks/useDailyData', () => ({
  useDailyReminders: () => ({
    result: { state: 'ready', stale: feed.stale, data: { pending, recent, delivery_running: true } },
    refresh: vi.fn(),
  }),
}));

import { RemindersPage } from './RemindersPage';

function renderEnded(status: DailyReminder['status']) {
  recent.splice(0, recent.length, { id: 1, text: 'Call the dentist', due_at: 1_700_000_000, status, fired_at: null, repeats: null });
  return renderToStaticMarkup(<MemoryRouter><RemindersPage /></MemoryRouter>);
}

describe('earlier reminders', () => {
  it('offers a new time for a missed reminder', () => {
    const html = renderEnded('missed');
    expect(html).toContain('Missed');
    expect(html).toMatch(/<button[^>]*aria-label="Reschedule: Call the dentist"[^>]*>Reschedule<\/button>/);
  });

  it('offers to repeat a sent reminder', () => {
    expect(renderEnded('done')).toMatch(/<button[^>]*aria-label="Remind me again: Call the dentist"[^>]*>Remind me again<\/button>/);
  });

  it('offers nothing for a cancelled reminder', () => {
    const html = renderEnded('cancelled');
    expect(html).toContain('Cancelled');
    expect(html).not.toContain('Call the dentist</button>');
    expect(html).not.toMatch(/Reschedule|Remind me again/);
  });
});

it('says how often an upcoming reminder repeats', () => {
  const item: DailyReminder = { id: 1, text: 'Take my pills', due_at: 1_700_000_000, status: 'pending', fired_at: null, repeats: null };
  pending.push(item, { ...item, id: 2, text: 'Post', repeats: 'every weekday' }, { ...item, id: 3, status: 'sending', repeats: 'every day' });
  const html = renderToStaticMarkup(<MemoryRouter><RemindersPage /></MemoryRouter>);
  pending.length = 0;
  expect(html).toMatch(/Post<\/p><small>[^<]* · Every weekday<\/small>/);
  expect(html).toMatch(/Take my pills<\/p><small>[^·<]*<\/small>/);
  expect(html).toContain('<small>Sending now</small>');
});

it('keeps the list and says so when it could not be updated', () => {
  feed.stale = true;
  const html = renderEnded('done');
  feed.stale = false;
  expect(html).toContain('Call the dentist');
  expect(html).toContain('may be out of date');
  expect(renderEnded('done')).not.toContain('may be out of date');
});

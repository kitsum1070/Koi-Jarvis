import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { describe, expect, it, vi } from 'vitest';
import type { DailyEntry } from '../../lib/daily-api';

const entries = vi.hoisted(() => [] as DailyEntry[]);
const missed = vi.hoisted(() => ({ count: undefined as number | undefined }));
vi.mock('../../hooks/useDailyData', () => ({
  useDailyReminders: () => ({
    result: { state: 'ready', stale: false, data: { pending: [], recent: [], missed: missed.count, delivery_running: true } },
    refresh: vi.fn(),
  }),
  useDailyEntries: () => ({ result: { state: 'ready', stale: false, data: entries }, refresh: vi.fn() }),
}));

import { DailyOverview } from './DailyOverview';
import { DueDateForm } from './DueDateForm';

function render(...shown: Partial<DailyEntry>[]) {
  entries.splice(0, entries.length, ...shown.map((entry, id) => ({ id, title: 'Essay', list: null, kind: 'task' as const, ...entry })));
  return renderToStaticMarkup(<MemoryRouter><DailyOverview /></MemoryRouter>);
}

describe('due dates in the lists', () => {
  it('shows an overdue date in words and offers to change it', () => {
    const html = render({ due_on: '2020-01-14' });
    expect(html).toMatch(/<button[^>]*aria-label="Overdue, [^"]*2020[^"]*\. Change the due date of Essay"[^>]*>Overdue, /);
  });

  it('offers a date for an entry without one, also from an older server', () => {
    for (const html of [render({ due_on: null }), render({})]) {
      expect(html).toContain('aria-label="Add a due date to Essay"');
      expect(html).not.toMatch(/>Due |Overdue/);
    }
  });
});

it('says how many reminders were missed, and leads to them', () => {
  const html = (count?: number) => { missed.count = count; return render(); };
  expect(html(2)).toMatch(/<a[^>]*href="\/reminders"[^>]*>2 reminders were missed<\/a> while Jarvis/);
  expect(html(1)).toContain('1 reminder was missed');
  for (const none of [0, undefined]) expect(html(none)).not.toContain('missed');
});

it('offers to remove a date only when there is one', () => {
  const form = (dueOn: string | null) => renderToStaticMarkup(
    <DueDateForm title="Essay" dueOn={dueOn} busy={false} onSave={vi.fn()} onClose={vi.fn()} />);
  expect(form('2027-01-14')).toMatch(/value="2027-01-14"[\s\S]*Remove date/);
  expect(form(null)).not.toContain('Remove date');
});

import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import type { Backup, Backups } from '../../lib/backups';
import { BackupsView } from './Backups';

const at = (hour: number, day = 5) => new Date(2025, 5, day, hour).getTime() / 1000;
const daily: Backup = { id: 'one', created_at: at(8), kind: 'daily', size: 2048, parts: ['lists'], damaged: [] };

function render(change: Partial<Backups> = {}, props: { error?: string; busy?: string; notice?: string; showAll?: boolean } = {}) {
  const state: Backups = {
    automatic: true, keep: 14, folder: 'C:\\jarvis\\backups', problem: null,
    parts: [{ id: 'reminders', label: 'Reminders' }, { id: 'lists', label: 'Lists' }],
    backups: [daily], waiting: null, last_restore: null, ...change,
  };
  return renderToStaticMarkup(<BackupsView state={state} error="" busy="" notice="" showAll={false}
    onRetry={vi.fn()} onMake={vi.fn()} onAsk={vi.fn()} onCancelRestore={vi.fn()} onShowAll={vi.fn()} {...props} />);
}
const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');

describe('backups', () => {
  it('says what is covered, what is not and where they are', () => {
    const html = text(render());
    expect(html).toContain('keeps the last 14');
    expect(html).toContain('Reminders and Lists.');
    expect(html).toContain('in daily ones for up to 14 days if Jarvis runs every day');
    expect(html).toMatch(/Not in a backup Koi\S+ own settings\./);
    expect(html).toContain('Koi keeps no chats that could be backed up');
    expect(html).toContain('Saved sign-ins, keys and messaging connections are left out');
    expect(html).toContain('C:\\jarvis\\backups');
  });

  it('names the backup on each button', () => {
    const html = render();
    expect(html).toMatch(/aria-label="Restore the backup from [^"]*2025/);
    expect(html).toMatch(/aria-label="Delete the backup from [^"]*2025/);
    expect(text(html)).toContain('Daily, 2 KB');
  });

  it('shows the newest five until asked for all', () => {
    const backups = Array.from({ length: 7 }, (_, i) => ({ ...daily, id: `b${i}` }));
    expect(render({ backups }).match(/<li/g)).toHaveLength(5);
    expect(render({ backups })).toContain('Show all 7 backups');
    expect(render({ backups }, { showAll: true }).match(/<li/g)).toHaveLength(7);
  });

  it('says a restore waits for a restart, and offers to cancel it', () => {
    const html = render({ waiting: { backup_id: 'one', parts: ['lists'] } });
    expect(text(html)).toMatch(/Restart Jarvis to restore everything from the backup made .*2025.*Nothing has changed yet/);
    expect(html).toContain('Cancel the restore');
    const some = render({ backups: [{ ...daily, parts: ['reminders', 'lists'] }], waiting: { backup_id: 'one', parts: ['lists'] } });
    expect(text(some)).toContain('restore Lists from the backup made');
  });

  it('tells how the last restore went', () => {
    const now = Date.now() / 1000;
    const done = text(render({
      backups: [{ ...daily, id: 'safe', kind: 'before-restore', created_at: at(9, 6) }, daily],
      last_restore: {
        ok: true, at: now, backup_created_at: at(8), message: '', safety_id: 'safe',
        keys_missing: ['intelligence.api_key'], kept_files: ['lists.db.damaged-1'],
      },
    }));
    expect(done).toContain('To undo it, restore the one made just before it');
    expect(done).toContain('Enter these keys again in config.toml: intelligence.api_key.');
    expect(done).toContain('lists.db.damaged-1');

    const failed = render({ last_restore: { ok: false, at: now, message: 'The disk is full.' } });
    expect(failed).toContain('role="alert"');
    expect(text(failed)).toContain('Jarvis could not restore a backup, so your data is as it was. The disk is full.');
    expect(render({ last_restore: { ok: false, at: now - 8 * 86400, message: 'The disk is full.' } })).not.toContain('The disk is full.');
  });

  it('says when daily backups are off or fail, and what was damaged', () => {
    expect(text(render({ automatic: false }))).toContain('Daily backups are off');
    expect(text(render({ problem: { message: 'The disk is full.', at: at(9) } }))).toContain('The last daily backup failed');
    expect(text(render({ backups: [{ ...daily, damaged: ['lists.db'] }] }))).toContain('Without lists.db, which was damaged');
    expect(text(render({ backups: [] }))).toContain('No backup yet');
  });

  it('keeps buttons in reach but inactive while it works', () => {
    const html = render({}, { busy: 'make' });
    expect(html).toContain('Backing up...');
    expect(html.match(/aria-disabled="true"/g)).toHaveLength(3);
    expect(html).not.toContain(' disabled=""');
  });
});

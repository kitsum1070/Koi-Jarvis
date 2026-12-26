import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import type { Memories } from '../lib/memories';

vi.mock('../lib/store', () => ({ useAppStore: vi.fn() }));

import { MemoryStatusRow } from './SettingsPage';

type Status = Parameters<typeof MemoryStatusRow>[0]['status'];
const render = (status: Status) =>
  renderToStaticMarkup(<MemoryStatusRow status={status} onRetry={vi.fn()} onOpen={vi.fn()} />);

const memory = { id: '1', text: 'Likes tea', created_at: null, held_back: false };
const memories: Memories = {
  learning: true,
  places: [
    { place: 'learned', in_use: true, read_in_part: false, readable: true, memories: [memory] },
    { place: 'notes', in_use: true, read_in_part: false, readable: true, memories: [{ ...memory, id: '2' }, { ...memory, id: '3' }] },
  ],
  files: [],
};

describe('Settings memory status', () => {
  it('shows the failure detail and a Retry action, then the recovered count', () => {
    const failed = render({ kind: 'error', message: 'Missing Authorization header' });
    expect(failed).toContain('Missing Authorization header');
    expect(failed).toContain('Retry');
    expect(failed).toContain('Unavailable');

    const recovered = render({ kind: 'ready', memories });
    expect(recovered).toContain('3 memories');
    expect(recovered).toContain('View');
    expect(recovered).not.toContain('Retry');
  });

  it('does not count text from files as memories', () => {
    const html = render({ kind: 'ready', memories: { ...memories, files: [{ name: 'a.txt', passages: 1200 }, { name: 'b.txt', passages: 1 }] } });
    expect(html).toContain('3 memories');
    expect(html).toContain(`Not counting ${(1201).toLocaleString()} passages from files.`);
  });

  it('says when the count is not complete', () => {
    const html = render({ kind: 'ready', memories: { ...memories, places: [{ ...memories.places[0], readable: false, memories: [] }] } });
    expect(html).toContain('Some memories could not be read.');
  });
});

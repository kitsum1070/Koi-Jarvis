import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import type { Memories, Memory, MemoryGroup } from '../../lib/memories';
import { MemoryList, MemoryListView } from './Memories';

const tea: Memory = { id: 'tea', text: 'Likes tea', created_at: 1_766_000_000, held_back: false };
const learned: MemoryGroup = { place: 'learned', in_use: true, read_in_part: false, readable: true, memories: [tea] };
const base: Memories = { learning: true, places: [learned], files: [] };

function render(change: Partial<Memories> | null = {}, props: Partial<Parameters<typeof MemoryListView>[0]> = {}) {
  return renderToStaticMarkup(
    <MemoryListView memories={change && { ...base, ...change }} loadError="" query="" usedInChat deleting="" deleteError={null}
      notice="" onRetry={vi.fn()} onSearch={vi.fn()} onDelete={vi.fn()} {...props} />,
  );
}

describe('memory list', () => {
  it('starts by loading, and offers a retry when that fails', () => {
    expect(renderToStaticMarkup(<MemoryList usedInChat />)).toContain('Loading memories...');
    const html = render(null, { loadError: 'Jarvis is not reachable.' });
    expect(html).toMatch(/role="alert"[^>]*>Jarvis is not reachable\./);
    expect(html).toContain('Try again');
  });

  it('names each delete button after its memory', () => {
    const html = render();
    expect(html).toContain('aria-label="Delete memory: Likes tea"');
    expect(html).toContain('2025');
    expect(html).not.toContain('Not ');
    expect(html).not.toContain('Search memories');
  });

  it('says when there are no memories, and whether Jarvis is learning', () => {
    const empty = { places: [{ ...learned, memories: [] }] };
    expect(render(empty)).toContain('Jarvis has no memories of you.');
    expect(render(empty)).not.toContain('Jarvis is not learning');
    expect(render({ ...empty, learning: false })).toContain('Jarvis is not learning from your chats.');
  });

  it('does not call the list empty when part of it could not be read', () => {
    const html = render({ places: [{ ...learned, memories: [], readable: false }] });
    expect(html).toContain('Jarvis could not read these.');
    expect(html).not.toContain('no memories');
  });

  it('marks memories that replies do not use', () => {
    const browser = 'Not used in Chat in this browser';
    expect(render({ places: [{ ...learned, in_use: false }] })).toContain('Not added to replies');
    expect(render({}, { usedInChat: false })).toContain(browser);
    expect(render({ places: [{ ...learned, place: 'profile' }] }, { usedInChat: false })).not.toContain(browser);
    expect(render({ places: [{ ...learned, place: 'notes', read_in_part: true }] })).toContain('too long to use in full');
    expect(render({ places: [{ ...learned, memories: [{ ...tea, held_back: true }] }] })).toContain('Held back');
  });

  it('keeps the list when a refresh or a delete fails', () => {
    const html = render({}, { loadError: 'Not reachable.', deleteError: { id: 'delete-learned-tea', text: 'Could not delete.' } });
    expect(html).toContain('This list may be out of date. Not reachable.');
    expect(html).toMatch(/role="alert"[^>]*>Could not delete\./);
    expect(html).toContain('Likes tea');
  });

  it('searches, and says how many match', () => {
    const html = render({ files: [{ name: 'a.txt', passages: 2 }] }, { query: 'coffee' });
    expect(html).toContain('No memories match.');
    expect(html).not.toContain('Likes tea');
    expect(html).not.toContain('no memories of you');
    expect(render({}, { query: 'tea' })).toContain('1 memory matches.');
  });

  it('shortens a long memory until it is opened', () => {
    const html = render({ places: [{ ...learned, memories: [{ ...tea, text: 'word '.repeat(200) + 'end' }] }] });
    expect(html).toContain('aria-expanded="false"');
    expect(html).not.toContain('end</p>');
  });

  it('names files without listing their text', () => {
    const html = render({ files: [{ name: 'C:\\notes\\a.txt', passages: 12 }] });
    expect(html).toContain('C:\\notes\\a.txt');
    expect(html).toContain('12 passages');
    expect(html).not.toMatch(/<section[^>]*hidden/);
  });

  it('hides the files during a search', () => {
    const html = render({ files: [{ name: 'a.txt', passages: 2 }] }, { query: 'tea' });
    expect(html).toMatch(/<section[^>]*aria-label="Text from files"[^>]*hidden=""/);
  });
});

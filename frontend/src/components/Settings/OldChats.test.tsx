import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, expect, it, vi } from 'vitest';
import { describeCheck, OldChats } from './OldChats';

afterEach(() => vi.unstubAllGlobals());

const check = (more: object) => describeCheck({ chats: 3, messages: 12, deleted: 0, missing: [], ...more });

it('is there only in a browser that has an older copy, and offers no delete before a comparison', () => {
  vi.stubGlobal('localStorage', { getItem: () => null });
  expect(renderToStaticMarkup(<OldChats />)).toBe('');
  vi.stubGlobal('localStorage', { getItem: () => '{}' });
  const html = renderToStaticMarkup(<OldChats />);
  expect(html).toContain('Compare with Jarvis');
  expect(html).toContain('Export this copy');
  expect(html).not.toContain('Delete this copy');
});

it('says what the comparison found', () => {
  expect(check({})).toBe('Jarvis has everything in this copy: 3 chats with 12 messages.');
  expect(check({ deleted: 1 })).toContain('You have deleted 1 of these chats since');
  expect(check({ deleted: 3 })).toBe('You have deleted all of these chats since, and they stay deleted.');
  expect(check({ chats: 0 })).toBe('There are no chats in this copy.');
  expect(check({ missing: ['Trip'] })).toBe('Jarvis does not have all of 1 chat: “Trip”. Keep this copy, and move the chats again.');
  expect(check({ missing: [...'abcdefg'] })).toContain('“e” and 2 more');
});

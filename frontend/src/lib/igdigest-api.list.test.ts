import { afterEach, expect, it, vi } from 'vitest';

const apiFetch = vi.hoisted(() => vi.fn());
vi.mock('./api', () => ({ apiFetch }));

import { listAllReels } from './igdigest-api';

afterEach(() => apiFetch.mockReset());

const page = (from: number, count: number) =>
  new Response(JSON.stringify({ reels: Array.from({ length: count }, (_, i) => ({ id: `R${from + i}` })) }));

it('reads the whole collection a page at a time, keeping a reel that moved between pages once', async () => {
  apiFetch.mockResolvedValueOnce(page(0, 500)).mockResolvedValueOnce(page(499, 20));
  expect(await listAllReels()).toHaveLength(519);
  expect(apiFetch.mock.calls.map(([path]) => path)).toEqual([
    '/v1/igdigest/reels?limit=500',
    '/v1/igdigest/reels?limit=500&offset=500',
  ]);
});

it('asks for removed reels only when told to', async () => {
  apiFetch.mockResolvedValueOnce(page(0, 1));
  await listAllReels({ removed: true });
  expect(apiFetch.mock.calls[0][0]).toBe('/v1/igdigest/reels?removed=true&limit=500');
});

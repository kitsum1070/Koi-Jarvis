import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// Every IG Digest call, including thumbnails, must go through apiFetch() so
// the Bearer header is sent when the local server has an API key.

const SETTINGS_KEY = 'openjarvis-settings';
const fetchMock = vi.fn<typeof fetch>();

class MemoryStorage {
  private store = new Map<string, string>();
  getItem(k: string): string | null {
    return this.store.has(k) ? (this.store.get(k) as string) : null;
  }
  setItem(k: string, v: string): void {
    this.store.set(k, String(v));
  }
  removeItem(k: string): void {
    this.store.delete(k);
  }
  clear(): void {
    this.store.clear();
  }
}

beforeEach(() => {
  vi.resetModules();
  fetchMock.mockReset();
  globalThis.fetch = fetchMock;
  (globalThis as unknown as { localStorage: MemoryStorage }).localStorage = new MemoryStorage();
  localStorage.setItem(SETTINGS_KEY, JSON.stringify({ apiKey: 'sk-local-123' }));
});

afterEach(() => {
  (globalThis as unknown as { localStorage?: MemoryStorage }).localStorage = undefined;
});

const okJson = (body: unknown) =>
  new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });

function authOf(call: unknown[]): string | undefined {
  const init = call[1] as RequestInit | undefined;
  return (init?.headers as Record<string, string> | undefined)?.Authorization;
}

describe('igdigest-api', () => {
  it('builds list queries and sends the API key', async () => {
    fetchMock.mockResolvedValue(okJson({ reels: [] }));
    const api = await import('./igdigest-api');
    await api.listReels({ verdicts: ['Gold', 'Silver'], unwatched: true, q: ' salmon ' });
    const [url] = fetchMock.mock.calls[0];
    expect(String(url)).toBe('/v1/igdigest/reels?verdict=gold%2Csilver&unwatched=true&q=salmon');
    expect(authOf(fetchMock.mock.calls[0])).toBe('Bearer sk-local-123');
  });

  it('posts changes with auth and encodes ids', async () => {
    fetchMock.mockImplementation(async () => okJson({ reel: {}, undo_days: 7 }));
    const api = await import('./igdigest-api');
    await api.removeReel('Abc_123-x');
    await api.rateReel('Abc_123-x', 'up');
    await api.setWatched('Abc_123-x', true);
    await api.restoreReel('Abc_123-x');
    const urls = fetchMock.mock.calls.map((c) => String(c[0]));
    expect(urls).toEqual([
      '/v1/igdigest/reels/Abc_123-x/remove',
      '/v1/igdigest/reels/Abc_123-x/rating',
      '/v1/igdigest/reels/Abc_123-x/watched',
      '/v1/igdigest/reels/Abc_123-x/restore',
    ]);
    for (const call of fetchMock.mock.calls) {
      expect((call[1] as RequestInit).method).toBe('POST');
      expect(authOf(call)).toBe('Bearer sk-local-123');
    }
    expect(JSON.parse(String((fetchMock.mock.calls[1][1] as RequestInit).body))).toEqual({ rating: 'up' });
  });

  it('fetches thumbnails with auth', async () => {
    fetchMock.mockResolvedValue(new Response(new Blob(['x'], { type: 'image/jpeg' }), { status: 200 }));
    const created = vi.fn(() => 'blob:thumb');
    (URL as unknown as { createObjectURL: typeof created }).createObjectURL = created;
    const api = await import('./igdigest-api');
    expect(await api.fetchThumbnailUrl('/v1/igdigest/thumbs/Abc_123-x')).toBe('blob:thumb');
    expect(authOf(fetchMock.mock.calls[0])).toBe('Bearer sk-local-123');
  });

  it('surfaces server error details', async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ detail: 'Reel not found' }), { status: 404 }));
    const api = await import('./igdigest-api');
    await expect(api.restoreReel('Missing01')).rejects.toThrow('Reel not found');
  });
});

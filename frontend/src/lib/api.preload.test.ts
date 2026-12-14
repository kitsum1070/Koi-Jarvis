import { beforeEach, describe, expect, it, vi } from 'vitest';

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
}

beforeEach(() => {
  vi.resetModules();
  fetchMock.mockReset();
  globalThis.fetch = fetchMock;
  (globalThis as unknown as { localStorage: MemoryStorage }).localStorage = new MemoryStorage();
});

function reply(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('preloadModel', () => {
  it('asks the server to load the model', async () => {
    fetchMock.mockResolvedValue(reply({ model: 'qwen3.5:9b', ready: true }));
    const { preloadModel } = await import('./api');

    await preloadModel('qwen3.5:9b', 'openjarvis');

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/v1/buddy/warm');
    expect(init?.method).toBe('POST');
    expect((init?.headers as Record<string, string>)['Content-Type']).toBe('application/json');
    expect(JSON.parse(String(init?.body))).toEqual({ model: 'qwen3.5:9b' });
  });

  it('sends the local API key', async () => {
    localStorage.setItem('openjarvis-settings', JSON.stringify({ apiKey: 'sk-local' }));
    fetchMock.mockResolvedValue(reply({ ready: true }));
    const { preloadModel } = await import('./api');

    await preloadModel('qwen3.5:9b');

    const headers = fetchMock.mock.calls[0][1]?.headers as Record<string, string>;
    expect(headers.Authorization).toBe('Bearer sk-local');
  });

  it('accepts a model another request is already loading', async () => {
    fetchMock.mockResolvedValue(reply({ ready: false, loading: true }));
    const { preloadModel } = await import('./api');

    await expect(preloadModel('qwen3.5:9b')).resolves.toBeUndefined();
  });

  it('fails when the server could not load the model', async () => {
    fetchMock.mockResolvedValue(reply({ ready: false }));
    const { preloadModel } = await import('./api');

    await expect(preloadModel('missing:1b')).rejects.toThrow('could not load');
  });

  it('fails on an error status', async () => {
    fetchMock.mockResolvedValue(reply({ detail: 'nope' }, 401));
    const { preloadModel } = await import('./api');

    await expect(preloadModel('qwen3.5:9b')).rejects.toThrow('401');
  });

  it('skips cloud models', async () => {
    const { preloadModel } = await import('./api');

    await preloadModel('gpt-4o');
    await preloadModel('provider/model', 'litellm');

    expect(fetchMock).not.toHaveBeenCalled();
  });
});

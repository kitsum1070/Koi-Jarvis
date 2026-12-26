import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// Regression: every call in connectors-api.ts must go through apiFetch()
// (not a bare fetch()) so the Bearer auth header is attached when
// OPENJARVIS_API_KEY is set. Direct fetch() calls silently 401 against an
// authenticated server -- the same bug class #266 fixed in api.ts, which
// this file was missed by. Confirmed live: with a real server + API key
// configured, /v1/connectors 401'd from the browser while every other
// endpoint (which already went through apiFetch) worked.

const SETTINGS_KEY = 'openjarvis-settings';
const fetchMock = vi.fn<typeof fetch>();

// Minimal in-memory localStorage stub so the helpers can run under node
// (no jsdom dependency) -- mirrors api.auth.test.ts.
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
  (globalThis as unknown as { localStorage: MemoryStorage }).localStorage =
    new MemoryStorage();
  localStorage.setItem(
    SETTINGS_KEY,
    JSON.stringify({ apiKey: 'sk-local-123' }),
  );
});

afterEach(() => {
  (globalThis as unknown as { localStorage?: MemoryStorage }).localStorage =
    undefined;
});

async function freshConnectorsApi() {
  // Re-import to pick up the current localStorage stub.
  return await import('./connectors-api');
}

function okJson(body: unknown = {}): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}

function authHeaderSent(): string | undefined {
  const [, init] = fetchMock.mock.calls[0] as [string, RequestInit?];
  const headers = init?.headers as Record<string, string> | undefined;
  return headers?.Authorization;
}

describe('connectors-api sends the Bearer auth header', () => {
  it('listConnectors', async () => {
    fetchMock.mockResolvedValue(okJson({ connectors: [] }));
    const { listConnectors } = await freshConnectorsApi();
    await listConnectors();
    expect(authHeaderSent()).toBe('Bearer sk-local-123');
  });

  it('getConnector', async () => {
    fetchMock.mockResolvedValue(okJson({}));
    const { getConnector } = await freshConnectorsApi();
    await getConnector('gmail');
    expect(authHeaderSent()).toBe('Bearer sk-local-123');
  });

  it('connectSource', async () => {
    fetchMock.mockResolvedValue(okJson({}));
    const { connectSource } = await freshConnectorsApi();
    await connectSource('gmail', {});
    expect(authHeaderSent()).toBe('Bearer sk-local-123');
  });

  it('disconnectSource', async () => {
    fetchMock.mockResolvedValue(okJson({}));
    const { disconnectSource } = await freshConnectorsApi();
    await disconnectSource('gmail');
    expect(authHeaderSent()).toBe('Bearer sk-local-123');
  });

  it('disconnectSource surfaces a 409 with its actionable backend detail', async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          detail: "Sync for 'gmail' is still stopping; indexed content was not purged",
        }),
        {
          status: 409,
          headers: { 'Content-Type': 'application/json' },
        },
      ),
    );
    const { ConnectorApiError, disconnectSource } = await freshConnectorsApi();

    await expect(disconnectSource('gmail')).rejects.toEqual(
      expect.objectContaining({
        name: ConnectorApiError.name,
        status: 409,
        message: expect.stringContaining('still stopping'),
      }),
    );
  });

  it('keeps a pending disconnect active and retries until cleanup succeeds', async () => {
    fetchMock
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: 'Sync is still stopping' }), {
          status: 409,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      .mockResolvedValueOnce(okJson({ status: 'disconnected' }));
    const onPending = vi.fn();
    const { disconnectSourceUntilComplete } = await freshConnectorsApi();

    await disconnectSourceUntilComplete('gmail', {
      retryDelayMs: 0,
      onPending,
    });

    expect(onPending).toHaveBeenCalledOnce();
    expect(onPending).toHaveBeenCalledWith('Sync is still stopping');
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('getSyncStatus', async () => {
    fetchMock.mockResolvedValue(okJson({}));
    const { getSyncStatus } = await freshConnectorsApi();
    await getSyncStatus('gmail');
    expect(authHeaderSent()).toBe('Bearer sk-local-123');
  });

  it('triggerSync', async () => {
    fetchMock.mockResolvedValue(okJson({}));
    const { triggerSync } = await freshConnectorsApi();
    await triggerSync('gmail');
    expect(authHeaderSent()).toBe('Bearer sk-local-123');
  });

  it('an expired source is not signed in again until a new sign-in succeeds', async () => {
    vi.useFakeTimers();
    const open = vi.fn(() => ({ closed: false }));
    vi.stubGlobal('window', { open });
    try {
      fetchMock
        .mockResolvedValueOnce(okJson({ connected: true, sign_in: { attempts: 1, ok: true } }))
        .mockResolvedValueOnce(okJson({ connected: true, sign_in: { attempts: 1, ok: true } }))
        .mockResolvedValueOnce(okJson({ connected: true, sign_in: { attempts: 2, ok: true } }));
      const { startServerOAuth } = await freshConnectorsApi();

      let resolved = false;
      const flow = startServerOAuth('spotify').then(() => {
        resolved = true;
      });
      await vi.advanceTimersByTimeAsync(2000);
      expect(resolved).toBe(false);
      await vi.advanceTimersByTimeAsync(2000);
      await flow;

      expect(resolved).toBe(true);
      expect(fetchMock).toHaveBeenCalledTimes(3);
      expect(open).toHaveBeenCalledOnce();
    } finally {
      vi.useRealTimers();
      vi.unstubAllGlobals();
    }
  });

  it('a cancelled sign-in is reported straight away', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('window', { open: vi.fn(() => ({ closed: false })) });
    try {
      fetchMock
        .mockResolvedValueOnce(okJson({ connected: true, sign_in: { attempts: 0, ok: false } }))
        .mockResolvedValueOnce(okJson({ connected: true, sign_in: { attempts: 1, ok: false } }));
      const { startServerOAuth } = await freshConnectorsApi();

      const flow = expect(startServerOAuth('gdrive')).rejects.toThrow('not completed');
      await vi.advanceTimersByTimeAsync(2000);
      await flow;
    } finally {
      vi.useRealTimers();
      vi.unstubAllGlobals();
    }
  });

  describe('a sign-in window that is left', () => {
    const waiting = () => okJson({ connected: false, sign_in: { attempts: 0, ok: false } });
    let popup: { closed: boolean; close: () => void };
    let inFront: boolean;

    beforeEach(() => {
      vi.useFakeTimers();
      popup = { closed: false, close: vi.fn() };
      inFront = false;
      vi.stubGlobal('window', { open: vi.fn(() => popup) });
      vi.stubGlobal('document', { hasFocus: () => inFront });
      fetchMock.mockImplementation(async () => waiting());
    });

    afterEach(() => {
      vi.useRealTimers();
      vi.unstubAllGlobals();
    });

    it('stops waiting once the window is closed and the page is in front', async () => {
      const { startServerOAuth } = await freshConnectorsApi();
      const settled = vi.fn();
      const flow = startServerOAuth('gdrive').catch((error) => { settled(); return error; });
      popup.closed = true;
      await vi.advanceTimersByTimeAsync(10_000);
      expect(settled).not.toHaveBeenCalled();
      inFront = true;
      await vi.advanceTimersByTimeAsync(2000);
      expect((await flow).message).toContain('closed before sign-in finished');
    });

    it('counts a sign-in that worked just before the window closed', async () => {
      const { startServerOAuth } = await freshConnectorsApi();
      const flow = startServerOAuth('gdrive');
      await vi.advanceTimersByTimeAsync(0);
      popup.closed = true;
      inFront = true;
      fetchMock.mockResolvedValue(okJson({ connected: true, sign_in: { attempts: 1, ok: true } }));
      await vi.advanceTimersByTimeAsync(2000);
      await expect(flow).resolves.toBeUndefined();
    });

    it('says when the browser blocked the window', async () => {
      vi.stubGlobal('window', { open: () => null });
      const { startServerOAuth } = await freshConnectorsApi();
      await expect(startServerOAuth('gdrive')).rejects.toThrow('Allow pop-ups');
    });

    it('closes the window and stops asking when cancelled', async () => {
      const { SignInCancelled, startServerOAuth } = await freshConnectorsApi();
      const controller = new AbortController();
      const flow = expect(startServerOAuth('gdrive', undefined, controller.signal)).rejects.toBeInstanceOf(SignInCancelled);
      await vi.advanceTimersByTimeAsync(2000);
      controller.abort();
      await flow;
      expect(popup.close).toHaveBeenCalledOnce();
      const asked = fetchMock.mock.calls.length;
      await vi.advanceTimersByTimeAsync(10_000);
      expect(fetchMock).toHaveBeenCalledTimes(asked);
    });
  });
});

describe('starting a channel again', () => {
  it('keeps the channel and passes on why it did not connect', async () => {
    const { restartAgentChannel } = await import('./api');
    fetchMock.mockResolvedValueOnce(okJson({ state: 'connected', last_error: '' }));
    await expect(restartAgentChannel('a1', 'b1')).resolves.toBeUndefined();
    expect(fetchMock.mock.calls).toEqual([
      [expect.stringContaining('/v1/managed-agents/a1/channels/b1/restart'), expect.objectContaining({ method: 'POST' })],
    ]);
    fetchMock.mockResolvedValueOnce(okJson({ state: 'invalid_credentials', last_error: 'SendBlue refused the keys.' }));
    await expect(restartAgentChannel('a1', 'b1')).rejects.toThrow('SendBlue refused the keys.');
  });
});

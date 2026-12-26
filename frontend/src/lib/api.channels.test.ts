import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const fetchMock = vi.fn<typeof fetch>();
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
const call = (i: number) => {
  const [url, init] = fetchMock.mock.calls[i];
  return { url, method: init?.method, headers: init?.headers as Record<string, string> };
};

beforeEach(() => {
  vi.resetModules();
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('localStorage', { getItem: () => JSON.stringify({ apiKey: 'sk-local-123' }) });
});
afterEach(() => vi.unstubAllGlobals());

describe('messaging channel requests', () => {
  it('send the API key when adding and removing a channel', async () => {
    fetchMock.mockImplementation(async () => json({ id: 'b1', runtime: { state: 'pending' } }));
    const { bindAgentChannel, unbindAgentChannel } = await import('./api');

    await bindAgentChannel('a1', 'slack', { bot_token: 'x' });
    await unbindAgentChannel('a1', 'b1');

    expect(call(0).headers.Authorization).toBe('Bearer sk-local-123');
    expect(call(1)).toMatchObject({ method: 'DELETE', headers: { Authorization: 'Bearer sk-local-123' } });
  });

  it('removes a channel the server refused and reports why', async () => {
    fetchMock.mockImplementation(async () =>
      json({ id: 'b1', runtime: { state: 'invalid_credentials', last_error: 'Missing api_key_id.' } }));
    const { bindAgentChannel } = await import('./api');

    await expect(bindAgentChannel('a1', 'sendblue', {})).rejects.toThrow('Missing api_key_id.');
    expect(call(1)).toMatchObject({ url: '/v1/managed-agents/a1/channels/b1', method: 'DELETE' });
  });

  it('treats a webhook or test message SendBlue refused as a failure', async () => {
    fetchMock.mockImplementation(async () => json({ registered: false, sent: false, status: 401 }));
    const { sendblueRegisterWebhook, sendblueTest } = await import('./api');

    await expect(sendblueRegisterWebhook('k', 's', 'https://x')).rejects.toThrow('401');
    await expect(sendblueTest('k', 's', '+1', '+2')).rejects.toThrow('401');
  });
});

describe('waitUntilConnected', () => {
  const list = (connected: boolean) => json({ connectors: [{ connector_id: 'notion', connected }] });

  it('returns once the source is connected, past a failed poll', async () => {
    fetchMock.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(list(false)).mockResolvedValueOnce(list(true));
    const { waitUntilConnected } = await import('./connectors-api');
    await expect(waitUntilConnected('notion', { delayMs: 0 })).resolves.toHaveLength(1);
  });

  it('fails when the source never connects', async () => {
    fetchMock.mockImplementation(async () => list(false));
    const { waitUntilConnected } = await import('./connectors-api');
    await expect(waitUntilConnected('notion', { attempts: 3, delayMs: 0 })).rejects.toThrow('did not connect');
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });
});

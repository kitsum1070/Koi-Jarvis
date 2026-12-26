import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiFetch, getBase } from './api';
import { checkServerStatus } from './server-status';

vi.mock('./api', () => ({ apiFetch: vi.fn(), getBase: vi.fn() }));

afterEach(() => { vi.resetAllMocks(); vi.unstubAllGlobals(); });

describe('server status', () => {
  it('distinguishes the configured target, engine health and unknown responses', async () => {
    vi.mocked(getBase).mockReturnValue('http://localhost:8000');
    for (const [response, expected] of [
      [new Response('{"status":"ok"}'), 'healthy'],
      [new Response('', { status: 503 }), 'unhealthy'],
      [new Response('', { status: 401 }), 'unknown'],
      [new Response('{"status":"other"}'), 'unknown'],
      [new Response('not json'), 'unknown'],
    ] as const) {
      vi.mocked(apiFetch).mockResolvedValueOnce(response);
      expect(await checkServerStatus()).toEqual({ target: 'http://localhost:8000', reachability: 'reachable', engine: expected });
    }
    vi.mocked(apiFetch).mockRejectedValueOnce(new Error('offline'));
    expect(await checkServerStatus()).toEqual({ target: 'http://localhost:8000', reachability: 'unreachable', engine: 'unknown' });
    expect(apiFetch).toHaveBeenCalledWith('/health', { cache: 'no-store' });
  });
});

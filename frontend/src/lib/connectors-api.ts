import { apiFetch, getBase } from './api';
import type { ConnectorInfo, SyncStatus, ConnectRequest, ConnectResponse } from '../types/connectors';

// ---------------------------------------------------------------------------
// Connectors API
// ---------------------------------------------------------------------------
//
// Every call here must go through apiFetch() (not a bare fetch()) so the
// Bearer auth header is attached when OPENJARVIS_API_KEY is set -- direct
// fetch() calls silently 401 against an authenticated server, exactly the
// bug apiFetch was introduced to prevent elsewhere (#266). This file was
// missed when that fix landed.

export async function listConnectors(): Promise<ConnectorInfo[]> {
  const res = await apiFetch('/v1/connectors');
  if (!res.ok) throw new Error(`Failed to list connectors: ${res.status}`);
  const data = await res.json();
  return data.connectors || [];
}

export async function getConnector(id: string): Promise<ConnectorInfo> {
  const res = await apiFetch(`/v1/connectors/${encodeURIComponent(id)}`);
  if (!res.ok) throw new Error(`Failed to get connector ${id}: ${res.status}`);
  return res.json();
}

export async function connectSource(id: string, req: ConnectRequest): Promise<ConnectResponse> {
  const res = await apiFetch(`/v1/connectors/${encodeURIComponent(id)}/connect`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
  });
  if (!res.ok) {
    // Surface the backend's actionable detail (e.g. malformed Client ID /
    // Secret) instead of a bare status code so the UI can render it.
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to connect ${id}: ${res.status}`);
  }
  return res.json();
}

/** The person gave up on the sign-in, so there is nothing to report. */
export class SignInCancelled extends Error {}

/** Open the provider's sign-in page in a popup and resolve once this sign-in
 *  succeeds. `connected` is no use here: a source whose sign-in has expired
 *  still reports it. */
export async function startServerOAuth(id: string, oauthStartPath?: string, signal?: AbortSignal): Promise<void> {
  const path = oauthStartPath || `/v1/connectors/${encodeURIComponent(id)}/oauth/start`;
  const before = (await getConnector(id)).sign_in?.attempts ?? 0;
  if (signal?.aborted) throw new SignInCancelled();
  const popup = window.open(`${getBase()}${path}`, '_blank', 'width=600,height=700');
  if (!popup) throw new Error('The browser blocked the sign-in window. Allow pop-ups for this page, then try again.');

  return new Promise((resolve, reject) => {
    const finish = (settle: () => void) => {
      clearInterval(interval);
      clearTimeout(timer);
      signal?.removeEventListener('abort', cancel);
      settle();
    };
    const cancel = () => {
      popup.close();
      finish(() => reject(new SignInCancelled()));
    };
    const interval = setInterval(async () => {
      // Read before asking the server: the window closes itself after a sign-in
      // that worked. Some providers cut the link to the window, which then looks
      // closed while it is open, so it only counts once this page is in front.
      const left = popup.closed && document.hasFocus();
      try {
        const { sign_in: latest } = await getConnector(id);
        if (latest && latest.attempts > before) {
          finish(() => (latest.ok ? resolve() : reject(new Error('Sign-in was not completed. Try again.'))));
          return;
        }
      } catch {
        // ignore transient polling errors
      }
      if (left) finish(() => reject(new Error('The sign-in window was closed before sign-in finished. Try again.')));
    }, 2000);
    const timer = setTimeout(() => finish(() => reject(new Error('Sign-in timed out. Try again.'))), 180000);
    signal?.addEventListener('abort', cancel, { once: true });
  });
}

/** Poll until the server reports the source as connected, and fail if it never does. */
export async function waitUntilConnected(
  id: string,
  { attempts = 20, delayMs = 2000, onWaiting }: {
    attempts?: number;
    delayMs?: number;
    onWaiting?: (attempt: number) => void;
  } = {},
): Promise<ConnectorInfo[]> {
  for (let i = 0; i < attempts; i++) {
    await new Promise((resolve) => setTimeout(resolve, delayMs));
    const list = await listConnectors().catch(() => []);
    if (list.some((c) => c.connector_id === id && c.connected)) return list;
    onWaiting?.(i);
  }
  throw new Error('This source did not connect. Check the details and try again.');
}

export class ConnectorApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = 'ConnectorApiError';
  }
}

export async function disconnectSource(
  id: string,
  signal?: AbortSignal,
): Promise<void> {
  const res = await apiFetch(`/v1/connectors/${encodeURIComponent(id)}/disconnect`, {
    method: 'POST',
    signal,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new ConnectorApiError(
      err.detail || `Failed to disconnect ${id}: ${res.status}`,
      res.status,
    );
  }
}

export interface DisconnectUntilCompleteOptions {
  signal?: AbortSignal;
  retryDelayMs?: number;
  onPending?: (message: string) => void;
}

function waitForDisconnectRetry(delayMs: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException('Disconnect cancelled', 'AbortError'));
      return;
    }

    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', handleAbort);
      resolve();
    }, delayMs);
    const handleAbort = () => {
      clearTimeout(timer);
      reject(new DOMException('Disconnect cancelled', 'AbortError'));
    };
    signal?.addEventListener('abort', handleAbort, { once: true });
  });
}

/**
 * Finish a disconnect even when the backend first returns 409 while an active
 * sync is stopping. The server deliberately keeps credentials and indexed
 * data intact until that worker exits; retrying is what completes cleanup.
 */
export async function disconnectSourceUntilComplete(
  id: string,
  {
    signal,
    retryDelayMs = 1500,
    onPending,
  }: DisconnectUntilCompleteOptions = {},
): Promise<void> {
  while (true) {
    try {
      await disconnectSource(id, signal);
      return;
    } catch (err) {
      if (!(err instanceof ConnectorApiError) || err.status !== 409) {
        throw err;
      }
      onPending?.(err.message);
      await waitForDisconnectRetry(retryDelayMs, signal);
    }
  }
}

export async function getSyncStatus(id: string): Promise<SyncStatus> {
  const res = await apiFetch(`/v1/connectors/${encodeURIComponent(id)}/sync`);
  if (!res.ok) throw new Error(`Failed to get sync status for ${id}: ${res.status}`);
  return res.json();
}

export async function triggerSync(id: string): Promise<{ connector_id: string; chunks_indexed: number; status: string }> {
  const res = await apiFetch(`/v1/connectors/${encodeURIComponent(id)}/sync`, {
    method: 'POST',
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Sync failed: ${res.status}`);
  }
  return res.json();
}

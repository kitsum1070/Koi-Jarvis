import { apiFetch, getBase } from './api';

export interface ServerStatus {
  target: string;
  reachability: 'reachable' | 'unreachable';
  engine: 'healthy' | 'unhealthy' | 'unknown';
}

/** Check the same server target used for chat. A model list alone cannot prove readiness. */
export async function checkServerStatus(): Promise<ServerStatus> {
  const target = getBase() || window.location.origin;
  try {
    const response = await apiFetch('/health', { cache: 'no-store' });
    if (response.status === 503) return { target, reachability: 'reachable', engine: 'unhealthy' };
    if (!response.ok) return { target, reachability: 'reachable', engine: 'unknown' };
    const body = await response.json().catch(() => null);
    return { target, reachability: 'reachable', engine: body?.status === 'ok' ? 'healthy' : 'unknown' };
  } catch {
    return { target, reachability: 'unreachable', engine: 'unknown' };
  }
}

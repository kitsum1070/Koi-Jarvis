import { apiFetch } from './api';

// ---------------------------------------------------------------------------
// IG Digest API (/v1/igdigest)
// ---------------------------------------------------------------------------
//
// Every call goes through apiFetch() so the Bearer auth header is attached
// when the local server runs with an API key. Thumbnails are fetched the same
// way and turned into object URLs, because a plain <img src> cannot send the
// Authorization header.

export type Verdict = 'Gold' | 'Silver' | 'Bronze';
export type Rating = 'up' | 'down' | null;

export const VERDICTS: Verdict[] = ['Gold', 'Silver', 'Bronze'];
/** Same list and order as the server's IG Digest categories. */
export const CATEGORIES = ['Cooking', 'Language', 'Life hacks', 'Study', 'World', 'Other'] as const;

export interface Recipe {
  serves?: string;
  time?: string;
  ingredients: string[];
  steps: string[];
}

export interface Reel {
  id: string;
  url: string;
  creator: string | null;
  category: string;
  verdict: Verdict;
  title: string;
  takeaway: string;
  /** The takeaway in Traditional Chinese (Hong Kong); null until translated. */
  takeaway_zh: string | null;
  insights: string[];
  action: string | null;
  caution: string | null;
  recipe: Recipe | null;
  watch_full: boolean;
  judged_from: string | null;
  thumbnail_url: string | null;
  source: string | null;
  posted: string | null;
  duration: number | null;
  collected_at: string;
  watched_at: string | null;
  watched: boolean;
  removed_at: string | null;
  rating: Rating;
  /** The judge's labels, set only after the user changed them. */
  ai_verdict?: Verdict | null;
  ai_category?: string | null;
}

export interface ReelQuery {
  verdicts?: Verdict[];
  unwatched?: boolean;
  q?: string;
  category?: string;
  removed?: boolean;
  limit?: number;
}

export interface IgDigestStatus {
  counts: {
    verdicts: Record<Verdict, { total: number; unwatched: number }>;
    categories?: Record<string, { total: number; unwatched: number }>;
    total: number;
    removed: number;
    seen: number;
  };
  last_run: string | null;
  undo_days: number;
  run: { login?: string; message?: string; pending_now: number; running: boolean };
  schedule?: IgDigestSchedule;
}

/** What the next automatic check does. Pauses only stop Saved, Following and Reels; DMs are still collected. */
export interface IgDigestSchedule {
  mode: 'full' | 'dm' | 'judge' | 'wait';
  next_run: string;
  paused: Array<'idle' | 'limit'>;
  restarting: boolean;
  last_watched: string | null;
  unwatched: number;
  max_unwatched: number;
  idle_days: number;
  interval_days: number;
}

async function json<T>(res: Response, what: string): Promise<T> {
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `${what} failed (${res.status})`);
  }
  return res.json() as Promise<T>;
}

const post = (path: string, body?: unknown) =>
  apiFetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

export function reelQueryString(query: ReelQuery): string {
  const params = new URLSearchParams();
  if (query.verdicts && query.verdicts.length) params.set('verdict', query.verdicts.join(',').toLowerCase());
  if (query.unwatched) params.set('unwatched', 'true');
  if (query.q && query.q.trim()) params.set('q', query.q.trim());
  if (query.category) params.set('category', query.category);
  if (query.removed) params.set('removed', 'true');
  if (query.limit) params.set('limit', String(query.limit));
  const s = params.toString();
  return s ? `?${s}` : '';
}

export async function listReels(query: ReelQuery = {}): Promise<Reel[]> {
  const res = await apiFetch(`/v1/igdigest/reels${reelQueryString(query)}`);
  return (await json<{ reels: Reel[] }>(res, 'Loading reels')).reels;
}

export async function fetchUnwatchedHighlights(limit = 6): Promise<{ reels: Reel[]; total: number }> {
  const res = await apiFetch(`/v1/igdigest/unwatched?limit=${limit}`);
  return json(res, 'Loading reels');
}

export async function fetchIgDigestStatus(): Promise<IgDigestStatus> {
  return json(await apiFetch('/v1/igdigest/status'), 'Loading status');
}

const reelPath = (id: string) => `/v1/igdigest/reels/${encodeURIComponent(id)}`;

export async function setWatched(id: string, watched: boolean): Promise<Reel> {
  return json(await post(`${reelPath(id)}/watched`, { watched }), 'Updating reel');
}

/** Thumbs down also removes the reel; the returned reel then has removed_at set. */
export async function rateReel(id: string, rating: Rating): Promise<Reel> {
  return json(await post(`${reelPath(id)}/rating`, { rating }), 'Saving rating');
}

export async function relabelReel(id: string, labels: { verdict?: Verdict; category?: string }): Promise<Reel> {
  return json(await post(`${reelPath(id)}/labels`, labels), 'Changing labels');
}

export async function removeReel(id: string): Promise<{ reel: Reel; undo_days: number }> {
  return json(await post(`${reelPath(id)}/remove`), 'Removing reel');
}

export async function restoreReel(id: string): Promise<Reel> {
  return json(await post(`${reelPath(id)}/restore`), 'Restoring reel');
}

export async function fetchThumbnailUrl(path: string): Promise<string> {
  const res = await apiFetch(path);
  if (!res.ok) throw new Error(`Thumbnail failed (${res.status})`);
  return URL.createObjectURL(await res.blob());
}

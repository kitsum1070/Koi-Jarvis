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
  /** Set by the user to keep a reel under Starred. */
  starred?: boolean;
  starred_at?: string | null;
  /** The judge's labels, set only after the user changed them. */
  ai_verdict?: Verdict | null;
  ai_category?: string | null;
}

/** A topic as the user sees it. `key` is what a reel's `category` holds and never changes. */
export interface Topic {
  key: string;
  name: string;
}

export const DEFAULT_TOPICS: Topic[] = CATEGORIES.map((c) => ({ key: c, name: c }));

export interface ReelQuery {
  verdicts?: Verdict[];
  unwatched?: boolean;
  q?: string;
  category?: string;
  removed?: boolean;
  limit?: number;
  offset?: number;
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
  topics?: Topic[];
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
  if (query.offset) params.set('offset', String(query.offset));
  const s = params.toString();
  return s ? `?${s}` : '';
}

export async function listReels(query: ReelQuery = {}): Promise<Reel[]> {
  const res = await apiFetch(`/v1/igdigest/reels${reelQueryString(query)}`);
  return (await json<{ reels: Reel[] }>(res, 'Loading reels')).reels;
}

const PAGE_SIZE = 500;

/** Every reel in the collection (or every removed one), fetched a page at a time. */
export async function listAllReels(query: Pick<ReelQuery, 'removed'> = {}): Promise<Reel[]> {
  const byId = new Map<string, Reel>();
  for (let offset = 0; ; offset += PAGE_SIZE) {
    const page = await listReels({ ...query, limit: PAGE_SIZE, offset });
    // A reel can move between two requests; keep it once.
    for (const reel of page) byId.set(reel.id, reel);
    if (page.length < PAGE_SIZE) return [...byId.values()];
  }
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

export async function starReel(id: string, starred: boolean): Promise<Reel> {
  return json(await post(`${reelPath(id)}/star`, { starred }), 'Saving the star');
}

/** The topics in the user's order, and the removed ones that can be put back. */
export interface TopicState {
  topics: Topic[];
  removed: Topic[];
}

/** One step. Each is applied to the list as the server has it, so two windows cannot overwrite each other. */
export type TopicChange =
  | { do: 'add'; name: string }
  | { do: 'rename'; key: string; name: string }
  | { do: 'order'; keys: string[] }
  | { do: 'remove'; key: string }
  | { do: 'restore'; key: string };

export async function fetchTopics(): Promise<TopicState> {
  const state = await json<Partial<TopicState>>(await apiFetch('/v1/igdigest/topics'), 'Loading topics');
  return { topics: state.topics ?? DEFAULT_TOPICS, removed: state.removed ?? [] };
}

/** No reel is changed by any of these. */
export async function changeTopics(change: TopicChange): Promise<TopicState> {
  const { do: step, ...body } = change;
  return json(await post(`/v1/igdigest/topics/${step}`, body), 'Saving topics');
}

export async function fetchPagePrefs(): Promise<Record<string, unknown>> {
  return (await json<{ prefs: Record<string, unknown> }>(await apiFetch('/v1/igdigest/prefs'), 'Loading settings')).prefs;
}

/** Saves the settings given and leaves the others. The request outlives the page, so leaving right after a change loses nothing. */
export async function savePagePrefs(change: Record<string, unknown>): Promise<void> {
  const res = await apiFetch('/v1/igdigest/prefs', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ prefs: change }),
    keepalive: true,
  });
  await json(res, 'Saving settings');
}

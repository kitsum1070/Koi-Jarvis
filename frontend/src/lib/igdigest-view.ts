import { VERDICTS, type Reel, type Topic, type Verdict } from './igdigest-api';

// ---------------------------------------------------------------------------
// What the IG Digest page shows: which reels, in which order, under which topic.
// Pure functions, so the rules can be tested without a browser.
// ---------------------------------------------------------------------------

export type ListKind = 'new' | 'watched' | 'starred' | 'removed';
export type SortKey = 'best' | 'newest' | 'oldest' | 'short' | 'recent' | 'gone';
export type SortKind = 'new' | 'old' | 'removed';

export interface Filters {
  verdicts: Record<Verdict, boolean>;
  starredOnly: boolean;
}

export const NO_FILTERS: Filters = { verdicts: { Gold: true, Silver: true, Bronze: true }, starredOnly: false };

export const OTHER = 'Other';

export const LIST_NAMES: Record<ListKind, string> = {
  new: 'New',
  watched: 'Watched',
  starred: 'Starred',
  removed: 'Removed',
};

/** The orders offered for New, for the lists of reels already seen, and for Removed. */
export const SORTS: Record<SortKind, Array<[SortKey, string]>> = {
  new: [
    ['best', 'Best first'],
    ['newest', 'Newest first'],
    ['oldest', 'Oldest first'],
    ['short', 'Shortest first'],
  ],
  old: [
    ['recent', 'Last watched first'],
    ['best', 'Best first'],
    ['newest', 'Newest first'],
    ['short', 'Shortest first'],
  ],
  removed: [
    ['gone', 'Last removed first'],
    ['best', 'Best first'],
    ['newest', 'Newest first'],
  ],
};

export const sortKind = (list: ListKind): SortKind => (list === 'new' ? 'new' : list === 'removed' ? 'removed' : 'old');

const RANK: Record<Verdict, number> = { Gold: 0, Silver: 1, Bronze: 2 };
// Dates arrive as ISO text, which sorts correctly letter by letter and far faster than by locale.
const text = (a: string | null | undefined, b: string | null | undefined) => {
  const x = a ?? '';
  const y = b ?? '';
  return x < y ? -1 : x > y ? 1 : 0;
};
const newest = (a: Reel, b: Reel) => text(b.collected_at, a.collected_at);

const ORDER: Record<SortKey, (a: Reel, b: Reel) => number> = {
  best: (a, b) => RANK[a.verdict] - RANK[b.verdict] || newest(a, b),
  newest,
  oldest: (a, b) => -newest(a, b),
  short: (a, b) => (a.duration ?? Infinity) - (b.duration ?? Infinity) || newest(a, b),
  recent: (a, b) => text(b.watched_at, a.watched_at) || newest(a, b),
  gone: (a, b) => text(b.removed_at, a.removed_at) || newest(a, b),
};

/** The topic a reel is shown under. One whose category is no longer a topic goes to Other. */
export function topicKey(reel: Reel, topics: Topic[]): string {
  return topics.some((t) => t.key === reel.category) ? reel.category : OTHER;
}

export function topicName(key: string, topics: Topic[]): string {
  return topics.find((t) => t.key === key)?.name ?? key;
}

/** Every word of the query must appear somewhere in the reel. */
export function matchesQuery(reel: Reel, query: string): boolean {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const recipe = reel.recipe ? [...reel.recipe.ingredients, ...reel.recipe.steps] : [];
  const hay = [reel.title, reel.takeaway, reel.takeaway_zh, reel.creator, reel.category, reel.action, ...reel.insights, ...recipe]
    .filter(Boolean)
    .join('\n')
    .toLowerCase();
  // Part of the reel's ID finds it too, from four characters on so that short words don't hit IDs by chance.
  const id = reel.id.toLowerCase();
  return words.every((w) => hay.includes(w) || (w.length >= 4 && id.includes(w)));
}

export interface ListOptions {
  list: ListKind;
  /** A topic key, or '' for all topics. */
  topic: string;
  topics: Topic[];
  filters: Filters;
  query: string;
  sort: SortKey;
  /** Starred reels first under Watched. */
  pin: boolean;
  /** Reels opened on this visit: watched on the server, still shown under New until the user leaves. */
  seen: ReadonlySet<string>;
}

function inList(reel: Reel, list: ListKind, seen: ReadonlySet<string>): boolean {
  if (list === 'new') return !reel.watched || seen.has(reel.id);
  if (list === 'watched') return reel.watched;
  if (list === 'starred') return !!reel.starred;
  return true;
}

/** The reels of one list and topic, filtered and in order. `reels` is the removed ones for the Removed list. */
export function listReelsFor(reels: Reel[], o: ListOptions): Reel[] {
  const order = ORDER[o.sort];
  return reels
    .filter(
      (r) =>
        inList(r, o.list, o.seen) &&
        (!o.topic || topicKey(r, o.topics) === o.topic) &&
        o.filters.verdicts[r.verdict] !== false &&
        (!o.filters.starredOnly || o.list === 'starred' || !!r.starred) &&
        matchesQuery(r, o.query),
    )
    .sort((a, b) => (o.list === 'watched' && o.pin ? Number(!!b.starred) - Number(!!a.starred) : 0) || order(a, b));
}

export function listCounts(reels: Reel[], removed: Reel[]): Record<ListKind, number> {
  return {
    new: reels.filter((r) => !r.watched).length,
    watched: reels.filter((r) => r.watched).length,
    starred: reels.filter((r) => r.starred).length,
    removed: removed.length,
  };
}

/** How many reels each topic holds in the current list, with '' for all of them. */
export function topicCounts(reels: Reel[], o: Omit<ListOptions, 'topic' | 'sort' | 'pin'>): Record<string, number> {
  const counts: Record<string, number> = { '': 0 };
  for (const t of o.topics) counts[t.key] = 0;
  for (const r of listReelsFor(reels, { ...o, topic: '', sort: 'newest', pin: false })) {
    // Under New the number is what is still unopened, not what is on screen.
    if (o.list === 'new' && r.watched) continue;
    counts[''] += 1;
    counts[topicKey(r, o.topics)] += 1;
  }
  return counts;
}

/** How many reels of each rating the list and topic hold, whatever the rating filter says. */
export function verdictCounts(reels: Reel[], o: Omit<ListOptions, 'sort' | 'pin'>): Record<Verdict, number> {
  const counts: Record<Verdict, number> = { Gold: 0, Silver: 0, Bronze: 0 };
  const all = { ...o, filters: { ...o.filters, verdicts: NO_FILTERS.verdicts }, sort: 'newest' as const, pin: false };
  for (const r of listReelsFor(reels, all)) counts[r.verdict] += 1;
  return counts;
}

/** How many filters hide something in this list. */
export function filtersOff(filters: Filters, list: ListKind): number {
  return VERDICTS.filter((v) => !filters.verdicts[v]).length + (filters.starredOnly && list !== 'starred' ? 1 : 0);
}

/** The reel before or after this one in the list, for the arrow keys. */
export function neighbour(list: Reel[], id: string, step: 1 | -1): Reel | null {
  const at = list.findIndex((r) => r.id === id);
  return at < 0 ? null : (list[at + step] ?? null);
}

/** A topic name as typed: single spaces, at most 24 characters. */
export function cleanTopicName(name: string): string {
  return name.replace(/\s+/g, ' ').trim().slice(0, 24);
}

/** "Deleted for good on 28 Dec". */
export function deletionText(removedAt: string | null, undoDays: number): string {
  const at = new Date(removedAt ?? '');
  if (Number.isNaN(at.getTime())) return '';
  at.setDate(at.getDate() + undoDays);
  return `Deleted for good on ${at.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}`;
}

const SOURCES: Record<string, string> = {
  dm: 'You sent this one',
  saved: 'From Saved posts',
  following: 'From a followed account',
  reels: 'Suggested by Instagram',
};

/** Where the reel came from, in words. */
export function sourceText(source: string | null): string {
  return (source && SOURCES[source]) || '';
}

/** "21 Dec", with the year when it is not this one. */
export function dateText(iso: string | null, now = new Date()): string {
  const at = new Date(iso ?? '');
  if (Number.isNaN(at.getTime())) return '';
  const year = at.getFullYear() === now.getFullYear() ? undefined : 'numeric';
  return at.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year });
}

/** How long ago, as short as a feed shows it: "today", "3d", "2w", "5mo", "1y". */
export function ageText(iso: string | null, now = new Date()): string {
  const at = new Date(iso ?? '');
  if (Number.isNaN(at.getTime())) return '';
  const midnight = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.max(0, Math.round((midnight(now) - midnight(at)) / 86_400_000));
  if (days < 1) return 'today';
  if (days < 14) return `${days}d`;
  if (days < 60) return `${Math.floor(days / 7)}w`;
  if (days < 365) return `${Math.floor(days / 30)}mo`;
  return `${Math.floor(days / 365)}y`;
}

const HUES: Record<string, number> = { Cooking: 45, Language: 255, 'Life hacks': 155, Study: 310, World: 215 };

/** A steady colour for a topic, used where a reel has no picture. Null for Other, which stays grey. */
export function topicHue(key: string): number | null {
  if (key === OTHER) return null;
  if (key in HUES) return HUES[key];
  let sum = 0;
  for (const ch of key) sum = (sum * 31 + (ch.codePointAt(0) ?? 0)) % 360;
  return sum;
}

/** "0:48" or "1:12". */
export function clockText(seconds: number | null): string {
  if (!seconds) return '';
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
}

// ---------------------------------------------------------------------------
// How the page is set up: the look, and where each part of an opened reel sits.
// ---------------------------------------------------------------------------

export interface Look {
  size: 's' | 'm' | 'l';
  gap: 's' | 'm' | 'l';
  text: 'full' | 'title';
  corners: 'round' | 'sharp';
  ts: 's' | 'm' | 'l';
  pos: 'left' | 'top' | 'right';
  bg: 'glow' | 'plain';
  /** The language of the summary on a tile, where the reel has both. */
  lang: 'en' | 'zh';
}

export const STANDARD_LOOK: Look = { size: 'm', gap: 'm', text: 'full', corners: 'round', ts: 'm', pos: 'left', bg: 'glow', lang: 'en' };

const LOOK_VALUES: { [K in keyof Look]: ReadonlyArray<Look[K]> } = {
  size: ['s', 'm', 'l'],
  gap: ['s', 'm', 'l'],
  text: ['full', 'title'],
  corners: ['round', 'sharp'],
  ts: ['s', 'm', 'l'],
  pos: ['left', 'top', 'right'],
  bg: ['glow', 'plain'],
  lang: ['en', 'zh'],
};

export const PARTS = ['take', 'points', 'care', 'recipe', 'acts', 'pic', 'others'] as const;
export type Part = (typeof PARTS)[number];
export const ZONES = ['l', 'm', 'r', 'b'] as const;
export type Zone = (typeof ZONES)[number];

export interface Layout {
  l: Part[];
  m: Part[];
  r: Part[];
  b: Part[];
  off: Part[];
  wl: number;
  wr: number;
}

export const PART_NAMES: Record<Part, string> = {
  take: 'Takeaway',
  points: 'Key points',
  care: 'Be careful',
  recipe: 'Recipe and next step',
  acts: 'Buttons',
  pic: 'Picture',
  others: 'Other Reels',
};

export const ZONE_NAMES: Record<Zone, string> = { l: 'Left column', m: 'Middle', r: 'Right column', b: 'Bottom row' };

export const READY_LAYOUTS: Record<string, Layout> = {
  'Text first': { l: [], m: ['take', 'points', 'care', 'recipe'], r: ['pic', 'acts'], b: ['others'], off: [], wl: 240, wr: 260 },
  'Picture first': { l: ['pic', 'acts'], m: ['take', 'points', 'care', 'recipe'], r: [], b: ['others'], off: [], wl: 280, wr: 240 },
  'Others at the side': { l: ['pic'], m: ['take', 'acts', 'points', 'care', 'recipe'], r: ['others'], b: [], off: [], wl: 260, wr: 220 },
};

export const MIN_WIDTH = 160;
export const MAX_WIDTH = 460;
const clampWidth = (n: unknown, fallback: number) =>
  typeof n === 'number' && Number.isFinite(n) ? Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, Math.round(n))) : fallback;

/** A stored layout made safe: every part exactly once, widths in range. */
export function cleanLayout(value: unknown): Layout {
  const base = READY_LAYOUTS['Text first'];
  const v = (value && typeof value === 'object' ? value : {}) as Partial<Record<keyof Layout, unknown>>;
  const used = new Set<Part>();
  const take = (list: unknown): Part[] =>
    (Array.isArray(list) ? list : []).filter((p): p is Part => PARTS.includes(p as Part) && !used.has(p as Part) && !!used.add(p as Part));
  const out: Layout = { l: take(v.l), m: take(v.m), r: take(v.r), b: take(v.b), off: take(v.off), wl: clampWidth(v.wl, base.wl), wr: clampWidth(v.wr, base.wr) };
  if (!used.size) return structuredClone(base);
  for (const p of PARTS) if (!used.has(p)) out.m.push(p);
  return out;
}

/** Puts a part at a place in a zone, or hides it with zone 'off'. Returns a new layout. */
export function movePart(layout: Layout, part: Part, zone: Zone | 'off', index: number): Layout {
  const next = structuredClone(layout);
  let at = index;
  for (const z of [...ZONES, 'off'] as const) {
    const i = next[z].indexOf(part);
    if (i < 0) continue;
    next[z].splice(i, 1);
    if (z === zone && i < at) at -= 1;
  }
  next[zone].splice(Math.max(0, Math.min(next[zone].length, at)), 0, part);
  return next;
}

export function zoneOf(layout: Layout, part: Part): Zone | 'off' {
  return ZONES.find((z) => layout[z].includes(part)) ?? 'off';
}

export interface PagePrefs {
  look: Look;
  layout: Layout;
  sort: Record<SortKind, SortKey>;
  pin: boolean;
}

export const STANDARD_PREFS: PagePrefs = {
  look: STANDARD_LOOK,
  layout: READY_LAYOUTS['Text first'],
  sort: { new: 'best', old: 'recent', removed: 'gone' },
  pin: true,
};

/** Stored settings made safe. Anything missing or unknown falls back to the standard. */
export function cleanPrefs(value: unknown): PagePrefs {
  const v = (value && typeof value === 'object' ? value : {}) as Record<string, unknown>;
  const rawLook = (v.look && typeof v.look === 'object' ? v.look : {}) as Record<string, unknown>;
  const look = { ...STANDARD_LOOK } as Record<keyof Look, string>;
  for (const k of Object.keys(LOOK_VALUES) as Array<keyof Look>) {
    if ((LOOK_VALUES[k] as readonly unknown[]).includes(rawLook[k])) look[k] = rawLook[k] as string;
  }
  const rawSort = (v.sort && typeof v.sort === 'object' ? v.sort : {}) as Record<string, unknown>;
  const sortIn = (kind: SortKind) =>
    SORTS[kind].some(([k]) => k === rawSort[kind]) ? (rawSort[kind] as SortKey) : STANDARD_PREFS.sort[kind];
  return {
    look: look as Look,
    layout: cleanLayout(v.layout),
    sort: { new: sortIn('new'), old: sortIn('old'), removed: sortIn('removed') },
    pin: typeof v.pin === 'boolean' ? v.pin : true,
  };
}

/** What a small copy of a picture says about the background it would make. */
export interface PictureColours {
  /** How far apart its colours are: 0 for one flat colour, about 50 for a bowl of vegetables. */
  variety: number;
  /** How strong they are on average, from 0 (grey) to 255. */
  strength: number;
}

/** Measures red, green, blue and alpha bytes, as a canvas gives them. */
export function pictureColours(pixels: ArrayLike<number>): PictureColours {
  const n = pixels.length / 4;
  if (!n) return { variety: 0, strength: 0 };
  let strength = 0;
  // Red against green, and yellow against blue: the two ways colours differ to the eye.
  const sum = [0, 0];
  const squares = [0, 0];
  for (let i = 0; i < pixels.length; i += 4) {
    const [r, g, b] = [pixels[i], pixels[i + 1], pixels[i + 2]];
    strength += (Math.max(r, g, b) - Math.min(r, g, b)) / n;
    [r - g, (r + g) / 2 - b].forEach((v, k) => {
      sum[k] += v / n;
      squares[k] += (v * v) / n;
    });
  }
  const spread = squares[0] - sum[0] ** 2 + squares[1] - sum[1] ** 2;
  return { variety: Math.sqrt(Math.max(0, spread)), strength };
}

/** Below this a blurred picture is one dull colour. */
const COLOURFUL = 32;

/** The first picture with several colours for the background, or the one with the most when all are dull. */
export function firstColourful(pictures: PictureColours[]): number {
  const varieties = pictures.map((p) => p.variety);
  const at = varieties.findIndex((v) => v >= COLOURFUL);
  return at >= 0 ? at : varieties.indexOf(Math.max(...varieties));
}

/** A dull picture gets its colours raised more, so the background is only grey when the picture is. */
export function backdropSaturation({ strength }: PictureColours): number {
  return Math.min(4, Math.max(1.5, 75 / Math.max(strength, 1)));
}

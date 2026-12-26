import { describe, expect, it } from 'vitest';

import { DEFAULT_TOPICS, type Reel } from './igdigest-api';
import {
  backdropSaturation,
  firstColourful,
  pictureColours,
  MAX_WIDTH,
  MIN_WIDTH,
  NO_FILTERS,
  PARTS,
  READY_LAYOUTS,
  STANDARD_PREFS,
  ZONES,
  cleanLayout,
  cleanPrefs,
  cleanTopicName,
  ageText,
  clockText,
  dateText,
  deletionText,
  filtersOff,
  listCounts,
  listReelsFor,
  matchesQuery,
  movePart,
  neighbour,
  sourceText,
  topicCounts,
  topicHue,
  topicKey,
  topicName,
  verdictCounts,
  zoneOf,
  type ListOptions,
} from './igdigest-view';

let n = 0;
function reel(over: Partial<Reel> = {}): Reel {
  n += 1;
  return {
    id: `r${n}`,
    url: `https://www.instagram.com/reel/r${n}/`,
    creator: 'sample_cook',
    category: 'Cooking',
    verdict: 'Silver',
    title: `Sample ${n}`,
    takeaway: 'Rinse the rice first.',
    takeaway_zh: null,
    insights: [],
    action: null,
    caution: null,
    recipe: null,
    watch_full: false,
    judged_from: null,
    thumbnail_url: null,
    source: 'saved',
    posted: null,
    duration: 30,
    collected_at: '2026-11-01T09:00:00',
    watched_at: null,
    watched: false,
    removed_at: null,
    rating: null,
    ...over,
  };
}

const options = (over: Partial<ListOptions> = {}): ListOptions => ({
  list: 'new',
  topic: '',
  topics: DEFAULT_TOPICS,
  filters: NO_FILTERS,
  query: '',
  sort: 'best',
  pin: true,
  seen: new Set(),
  ...over,
});
const ids = (reels: Reel[]) => reels.map((r) => r.id);

describe('lists', () => {
  const fresh = reel({ id: 'fresh' });
  const watched = reel({ id: 'watched', watched: true, watched_at: '2026-11-03T09:00:00' });
  const starred = reel({ id: 'starred', watched: true, watched_at: '2026-11-02T09:00:00', starred: true });
  const all = [fresh, watched, starred];

  it('keeps new, watched and starred reels apart', () => {
    expect(ids(listReelsFor(all, options()))).toEqual(['fresh']);
    expect(ids(listReelsFor(all, options({ list: 'watched', pin: false, sort: 'recent' })))).toEqual(['watched', 'starred']);
    expect(ids(listReelsFor(all, options({ list: 'starred' })))).toEqual(['starred']);
  });

  it('keeps a reel opened on this visit under New, and counts only what is unopened', () => {
    const seen = new Set(['watched']);
    expect(ids(listReelsFor(all, options({ seen }))).sort()).toEqual(['fresh', 'watched']);
    expect(topicCounts(all, options({ seen }))['']).toBe(1);
  });

  it('puts starred reels first under Watched only when asked', () => {
    expect(ids(listReelsFor(all, options({ list: 'watched', sort: 'recent', pin: true })))).toEqual(['starred', 'watched']);
  });

  it('shows every removed reel in the Removed list', () => {
    const gone = [reel({ id: 'gone', removed_at: '2026-11-02T10:00:00', watched: true })];
    expect(ids(listReelsFor(gone, options({ list: 'removed', sort: 'recent' })))).toEqual(['gone']);
  });

  it('counts each list', () => {
    expect(listCounts(all, [reel({ removed_at: 'x' })])).toEqual({ new: 1, watched: 2, starred: 1, removed: 1 });
  });
});

describe('order', () => {
  const gold = reel({ id: 'gold', verdict: 'Gold', collected_at: '2026-11-01T09:00:00', duration: 90 });
  const silverNew = reel({ id: 'silverNew', collected_at: '2026-11-05T09:00:00', duration: 20 });
  const bronze = reel({ id: 'bronze', verdict: 'Bronze', collected_at: '2026-11-03T09:00:00', duration: null });
  const all = [bronze, silverNew, gold];

  it('sorts by rating, date and length', () => {
    expect(ids(listReelsFor(all, options({ sort: 'best' })))).toEqual(['gold', 'silverNew', 'bronze']);
    expect(ids(listReelsFor(all, options({ sort: 'newest' })))).toEqual(['silverNew', 'bronze', 'gold']);
    expect(ids(listReelsFor(all, options({ sort: 'oldest' })))).toEqual(['gold', 'bronze', 'silverNew']);
    // A reel with no known length goes last.
    expect(ids(listReelsFor(all, options({ sort: 'short' })))).toEqual(['silverNew', 'gold', 'bronze']);
  });

  it('does not change the list it was given', () => {
    listReelsFor(all, options({ sort: 'best' }));
    expect(ids(all)).toEqual(['bronze', 'silverNew', 'gold']);
  });

  it('finds the reel before and after', () => {
    expect(neighbour(all, 'silverNew', 1)?.id).toBe('gold');
    expect(neighbour(all, 'silverNew', -1)?.id).toBe('bronze');
    expect(neighbour(all, 'gold', 1)).toBeNull();
    expect(neighbour(all, 'missing', 1)).toBeNull();
  });
});

describe('topics', () => {
  const topics = [
    { key: 'Cooking', name: 'Food' },
    { key: 'Other', name: 'Other' },
  ];

  it('shows a reel under Other when its topic was removed, without changing the reel', () => {
    const study = reel({ category: 'Study' });
    expect(topicKey(study, topics)).toBe('Other');
    expect(study.category).toBe('Study');
    expect(topicKey(reel(), topics)).toBe('Cooking');
  });

  it('uses the name the user gave a topic', () => {
    expect(topicName('Cooking', topics)).toBe('Food');
    expect(topicName('Gone', topics)).toBe('Gone');
  });

  it('counts per topic in the current list', () => {
    const all = [reel(), reel(), reel({ category: 'Study' }), reel({ watched: true })];
    expect(topicCounts(all, options({ topics }))).toEqual({ '': 3, Cooking: 2, Other: 1 });
    expect(ids(listReelsFor(all, options({ topics, topic: 'Other' })))).toHaveLength(1);
  });

  it('tidies a typed topic name', () => {
    expect(cleanTopicName('  Week   night  ')).toBe('Week night');
    expect(cleanTopicName('x'.repeat(40))).toHaveLength(24);
  });
});

describe('search and filters', () => {
  const rice = reel({ title: 'Fried rice', takeaway_zh: '炒飯', insights: ['Use cold rice'] });
  const maths = reel({ title: 'Mental maths', creator: 'numbers.daily', verdict: 'Gold', starred: true });

  it('needs every word, in any field', () => {
    expect(matchesQuery(rice, 'cold FRIED')).toBe(true);
    expect(matchesQuery(rice, '炒飯')).toBe(true);
    expect(matchesQuery(maths, 'numbers')).toBe(true);
    expect(matchesQuery(rice, 'fried maths')).toBe(false);
    expect(matchesQuery(rice, '   ')).toBe(true);
    // Inside the recipe and the next step, and by the reel's own id.
    const soup = reel({ id: 'SoupReel9', title: 'Soup', recipe: { ingredients: ['2 tbsp miso'], steps: ['Simmer gently'] }, action: 'Freeze a batch' });
    expect(matchesQuery(soup, 'tbsp simmer')).toBe(true);
    expect(matchesQuery(soup, 'batch')).toBe(true);
    expect(matchesQuery(soup, 'soupreel9')).toBe(true);
    expect(matchesQuery(soup, 'REEL9')).toBe(true);
    expect(matchesQuery(soup, 'soup el9')).toBe(false);
  });

  it('filters by rating and by star', () => {
    const noGold = { verdicts: { Gold: false, Silver: true, Bronze: true }, starredOnly: false };
    expect(ids(listReelsFor([rice, maths], options({ filters: noGold })))).toEqual([rice.id]);
    const stars = { ...NO_FILTERS, starredOnly: true };
    expect(ids(listReelsFor([rice, maths], options({ filters: stars })))).toEqual([maths.id]);
    expect(filtersOff(noGold, 'new')).toBe(1);
    expect(filtersOff(stars, 'new')).toBe(1);
    // Under Starred the star filter changes nothing, so it is not counted.
    expect(filtersOff(stars, 'starred')).toBe(0);
    expect(filtersOff(NO_FILTERS, 'new')).toBe(0);
  });
});

describe('small texts', () => {
  it('writes lengths as a clock', () => {
    expect(clockText(48)).toBe('0:48');
    expect(clockText(72)).toBe('1:12');
    expect(clockText(null)).toBe('');
  });

  it('says where a reel came from and when it is deleted', () => {
    expect(sourceText('dm')).toBe('You sent this one');
    expect(sourceText('unknown')).toBe('');
    expect(sourceText(null)).toBe('');
    expect(deletionText('2026-12-21T10:00:00', 7)).toBe('Deleted for good on 28 Dec');
    expect(deletionText(null, 7)).toBe('');
  });
});

describe('layout of an opened reel', () => {
  const placed = (layout: ReturnType<typeof cleanLayout>) => [...ZONES, 'off' as const].flatMap((z) => layout[z]).sort();

  it('keeps every part exactly once in each ready layout', () => {
    for (const layout of Object.values(READY_LAYOUTS)) expect(placed(layout)).toEqual([...PARTS].sort());
  });

  it('repairs a stored layout', () => {
    const fixed = cleanLayout({ l: ['pic', 'pic', 'nonsense'], m: ['take'], wl: 9999, wr: 'wide' });
    expect(placed(fixed)).toEqual([...PARTS].sort());
    expect(fixed.l).toEqual(['pic']);
    expect(fixed.wl).toBe(MAX_WIDTH);
    expect(fixed.wr).toBe(READY_LAYOUTS['Text first'].wr);
    expect(cleanLayout({ wl: 1 }).wl).toBe(READY_LAYOUTS['Text first'].wl);
    expect(cleanLayout({ m: ['take'], wl: 1 }).wl).toBe(MIN_WIDTH);
    expect(cleanLayout(null)).toEqual(READY_LAYOUTS['Text first']);
    expect(cleanLayout('x')).not.toBe(READY_LAYOUTS['Text first']);
  });

  it('moves a part between and within columns without losing any', () => {
    const start = READY_LAYOUTS['Text first'];
    const moved = movePart(start, 'pic', 'l', 0);
    expect(moved.l).toEqual(['pic']);
    expect(moved.r).toEqual(['acts']);
    expect(start.r).toEqual(['pic', 'acts']);
    expect(placed(moved)).toEqual([...PARTS].sort());
    // Later within the same column: the index counts the part itself.
    expect(movePart(start, 'take', 'm', 2).m).toEqual(['points', 'take', 'care', 'recipe']);
    expect(movePart(start, 'points', 'm', 0).m).toEqual(['points', 'take', 'care', 'recipe']);
    expect(movePart(start, 'take', 'm', -5).m[0]).toBe('take');
    expect(movePart(start, 'take', 'm', 99).m.slice(-1)).toEqual(['take']);
  });

  it('hides a part and brings it back', () => {
    const hidden = movePart(READY_LAYOUTS['Text first'], 'others', 'off', 0);
    expect(zoneOf(hidden, 'others')).toBe('off');
    expect(hidden.b).toEqual([]);
    expect(zoneOf(movePart(hidden, 'others', 'm', 99), 'others')).toBe('m');
  });
});

describe('stored page settings', () => {
  it('falls back to the standard for anything missing or unknown', () => {
    expect(cleanPrefs(null)).toEqual(STANDARD_PREFS);
    expect(cleanPrefs('nonsense')).toEqual(STANDARD_PREFS);
    const prefs = cleanPrefs({ look: { size: 'l', pos: 'sideways', bg: 'plain' }, sort: { new: 'recent', old: 'short' }, pin: false });
    expect(prefs.look).toEqual({ ...STANDARD_PREFS.look, size: 'l', bg: 'plain' });
    // "Last watched first" is not an order for New.
    expect(prefs.sort).toEqual({ new: 'best', old: 'short', removed: 'gone' });
    expect(prefs.pin).toBe(false);
  });

  it('survives a round trip', () => {
    const prefs = cleanPrefs({ look: { ts: 'l' }, layout: READY_LAYOUTS['Picture first'], pin: true });
    expect(cleanPrefs(JSON.parse(JSON.stringify(prefs)))).toEqual(prefs);
  });
});

describe('small facts on a tile', () => {
  it('gives the day a reel was collected, with the year only when it is another one', () => {
    const now = new Date('2026-12-23T10:00:00');
    expect(dateText('2026-12-21T09:00:00', now)).toBe('21 Dec');
    expect(dateText('2025-03-02T09:00:00', now)).toBe('2 Mar 2025');
    expect(dateText(null, now)).toBe('');
    expect(dateText('not a date', now)).toBe('');
  });

  it('says how long ago in a few letters', () => {
    const now = new Date('2026-12-23T10:00:00');
    expect(ageText('2026-12-23T01:00:00', now)).toBe('today');
    expect(ageText('2026-12-22T23:00:00', now)).toBe('1d');
    expect(ageText('2026-12-10T12:00:00', now)).toBe('13d');
    expect(ageText('2026-12-01T12:00:00', now)).toBe('3w');
    expect(ageText('2026-08-01T12:00:00', now)).toBe('4mo');
    expect(ageText('2024-08-01T12:00:00', now)).toBe('2y');
    expect(ageText('2027-01-01T12:00:00', now)).toBe('today');
    expect(ageText(null, now)).toBe('');
  });

  it('gives each topic a steady colour, and none to Other', () => {
    expect(topicHue('Cooking')).toBe(45);
    expect(topicHue('Other')).toBeNull();
    const gym = topicHue('Gym');
    expect(gym).toBe(topicHue('Gym'));
    expect(gym).toBeGreaterThanOrEqual(0);
    expect(gym).toBeLessThan(360);
    expect(topicHue('語言')).not.toBe(gym);
  });

  it('counts the reels of each rating whatever the rating filter hides', () => {
    const reels = [reel({ id: 'a', verdict: 'Gold' }), reel({ id: 'b', verdict: 'Gold', category: 'Study' }), reel({ id: 'c', verdict: 'Bronze' }), reel({ id: 'd', verdict: 'Silver', watched: true })];
    const o = { list: 'new' as const, topic: '', topics: DEFAULT_TOPICS, query: '', seen: new Set<string>() };
    const hidden = { verdicts: { Gold: false, Silver: true, Bronze: true }, starredOnly: false };
    expect(verdictCounts(reels, { ...o, filters: hidden })).toEqual({ Gold: 2, Silver: 0, Bronze: 1 });
    expect(verdictCounts(reels, { ...o, filters: hidden, topic: 'Study' })).toEqual({ Gold: 1, Silver: 0, Bronze: 0 });
  });

  it('orders the removed list by when each reel was removed', () => {
    const reels = [reel({ id: 'a', removed_at: '2026-12-01T00:00:00' }), reel({ id: 'b', removed_at: '2026-12-20T00:00:00' })];
    const o = { list: 'removed' as const, topic: '', topics: DEFAULT_TOPICS, filters: NO_FILTERS, query: '', seen: new Set<string>(), pin: true };
    expect(listReelsFor(reels, { ...o, sort: 'gone' }).map((r) => r.id)).toEqual(['b', 'a']);
  });
});

describe('the background colours', () => {
  const of = (variety: number, strength = 0) => ({ variety, strength });

  it('are measured by how far apart and how strong they are', () => {
    const grey = [128, 128, 128, 255];
    const red = [255, 0, 0, 255];
    const blue = [0, 0, 255, 255];
    expect(pictureColours([...grey, ...grey])).toEqual({ variety: 0, strength: 0 });
    expect(pictureColours([...red, ...red])).toEqual({ variety: 0, strength: 255 });
    expect(pictureColours([...red, ...blue]).variety).toBeGreaterThan(100);
    expect(pictureColours([])).toEqual({ variety: 0, strength: 0 });
  });

  it('come from the first picture with several colours, else from the one with the most', () => {
    expect(firstColourful([of(12), of(44), of(90)])).toBe(1);
    expect(firstColourful([of(12), of(30), of(20)])).toBe(1);
    expect(firstColourful([])).toBe(-1);
  });

  it('are raised for a dull picture and nearly left alone for a vivid one', () => {
    expect(backdropSaturation(of(0, 120))).toBe(1.5);
    expect(backdropSaturation(of(0, 25))).toBe(3);
    expect(backdropSaturation(of(0, 0))).toBe(4);
  });
});

import type { ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { describe, expect, it } from 'vitest';

import { IgDigestHighlights } from '../Dashboard/IgDigestCard';
import { DEFAULT_TOPICS, type IgDigestStatus, type Reel } from '../../lib/igdigest-api';
import { NO_FILTERS, READY_LAYOUTS, STANDARD_LOOK, movePart } from '../../lib/igdigest-view';
import { readPlace } from '../../pages/IgDigestPage';
import { Notice, Rail, Tools, type RailProps } from './Library';
import { LookPanel, TopicEditor } from './LookPanel';
import { OpenedReel, type OpenedReelProps } from './OpenedReel';
import { Tile } from './ReelCard';
import { ReelTakeaway } from './ReelTakeaway';

const base: Reel = {
  id: 'Sample001',
  url: 'https://www.instagram.com/reel/Sample001/',
  creator: 'sample_cook',
  category: 'Cooking',
  verdict: 'Gold',
  title: 'Rinse rice for fluffier grains',
  takeaway: 'Rinsing removes **surface starch**.',
  takeaway_zh: '洗米可以去除**表面澱粉**。',
  insights: ['Rinse three times', 'Use a `1:1.2` ratio'],
  action: 'Try it tonight.',
  caution: 'Do not soak overnight.',
  recipe: { serves: '2', time: '20 min', ingredients: ['200 g rice'], steps: ['Rinse', 'Simmer'] },
  watch_full: true,
  judged_from: 'caption, transcript, frames',
  thumbnail_url: null,
  source: 'following',
  posted: '2026-10-01',
  duration: 48,
  collected_at: '2026-11-01T09:00:00',
  watched_at: null,
  watched: false,
  removed_at: null,
  rating: null,
};

const nothing = () => {};
const render = (node: ReactNode) => renderToStaticMarkup(<MemoryRouter>{node}</MemoryRouter>);

describe('Tile', () => {
  it('shows the title, rating, length, topic and the start of the takeaway', () => {
    const html = render(<Tile reel={base} topics={DEFAULT_TOPICS} showTopic onOpen={nothing} onStar={nothing} />);
    expect(html).toContain('Rinse rice for fluffier grains');
    expect(html).toContain('class="v-Gold"');
    // Length, how long ago it was collected, then the topic.
    expect(html).toMatch(/ · 0:48 · <span title="Collected 1 Nov"><span aria-hidden="true">\d+(d|w|mo|y)<\/span><span class="vh">collected 1 Nov<\/span><\/span> · Cooking/);
    expect(html).toContain('<strong>surface starch</strong>');
    expect(html).toContain('data-reel="Sample001"');
    // J and K step through the tiles.
    expect(html).toContain('data-kbd-item=""');
    expect(html).not.toContain('Opened');
  });

  it('has a star that says whether it is on', () => {
    const off = render(<Tile reel={base} topics={DEFAULT_TOPICS} onOpen={nothing} onStar={nothing} />);
    expect(off).toContain('aria-label="Star: Rinse rice for fluffier grains"');
    expect(off).toContain('aria-pressed="false"');
    const on = render(<Tile reel={{ ...base, starred: true }} topics={DEFAULT_TOPICS} onOpen={nothing} onStar={nothing} />);
    expect(on).toContain('aria-pressed="true"');
  });

  it('has a menu for watched, like, dislike and remove, so none of them needs the reel opened', () => {
    const actions = { onWatched: nothing, onRate: nothing, onRemove: nothing, onRestore: nothing };
    const html = render(<Tile reel={base} topics={DEFAULT_TOPICS} onOpen={nothing} onStar={nothing} actions={actions} />);
    expect(html).toContain('aria-label="More for: Rinse rice for fluffier grains"');
    expect(html).toContain('aria-haspopup="true"');
    expect(html).toContain('aria-expanded="false"');
    // The menu button is beside the button that opens the reel, never inside it.
    expect(html.indexOf('class="dots"')).toBeGreaterThan(html.indexOf('</button>'));
    expect(render(<Tile reel={base} topics={DEFAULT_TOPICS} onOpen={nothing} />)).not.toContain('class="dots"');
  });

  it('shows the title on the colour of its topic when the reel has no picture', () => {
    const html = render(<Tile reel={base} topics={DEFAULT_TOPICS} onOpen={nothing} />);
    expect(html).toMatch(/<span class="np" style="--h:45" aria-hidden="true"><span>Rinse rice for fluffier grains<\/span>/);
    const other = render(<Tile reel={{ ...base, category: 'Gone topic' }} topics={DEFAULT_TOPICS} onOpen={nothing} />);
    expect(other).toContain('class="np grey"');
  });

  it('can show the summary in Chinese where the reel has one', () => {
    const zh = render(<Tile reel={base} topics={DEFAULT_TOPICS} chinese onOpen={nothing} />);
    expect(zh).toContain('<span class="s" lang="zh-HK">洗米可以去除<strong>表面澱粉</strong>');
    const none = render(<Tile reel={{ ...base, takeaway_zh: null }} topics={DEFAULT_TOPICS} chinese onOpen={nothing} />);
    expect(none).toContain('<strong>surface starch</strong>');
  });

  it('marks a reel opened on this visit', () => {
    const html = render(<Tile reel={{ ...base, watched: true }} topics={DEFAULT_TOPICS} seen showTopic onOpen={nothing} />);
    expect(html).toContain('is-seen');
    expect(html).toContain('Opened');
    expect(html).not.toContain('aria-pressed');
  });

  it('says when a removed reel is deleted for good', () => {
    const gone = { ...base, removed_at: '2026-12-21T10:00:00' };
    const html = render(<Tile reel={gone} topics={DEFAULT_TOPICS} undoDays={7} onOpen={nothing} />);
    expect(html).toContain('Deleted for good on 28 Dec');
    expect(html).not.toContain('surface starch');
  });

  it('uses the name the user gave the topic, and Other for a topic that is gone', () => {
    const topics = [
      { key: 'Cooking', name: 'Food' },
      { key: 'Other', name: 'Other' },
    ];
    expect(render(<Tile reel={base} topics={topics} showTopic onOpen={nothing} />)).toContain('</span> · Food</span>');
    expect(render(<Tile reel={{ ...base, category: 'Study' }} topics={topics} showTopic onOpen={nothing} />)).toContain('</span> · Other</span>');
  });
});

describe('Rail', () => {
  const props: RailProps = {
    list: 'new',
    topic: 'Cooking',
    topics: DEFAULT_TOPICS,
    listCounts: { new: 16, watched: 47, starred: 11, removed: 0 },
    topicCounts: { '': 16, Cooking: 4, Study: 0 },
    status: null,
    onList: nothing,
    onTopic: nothing,
    onEditTopics: nothing,
    onCustomise: nothing,
  };

  it('lists the lists and the topics, with the current one of each marked', () => {
    const html = render(<Rail {...props} />);
    expect(html).toContain('<h1>IG Digest</h1>');
    expect(html.match(/aria-current="true"/g)).toHaveLength(2);
    expect(html).toMatch(/aria-current="true"[^>]*><span class="nm"><svg.*?<\/svg>New<\/span>/);
    expect(html).toMatch(/aria-current="true"[^>]*><span class="nm">Cooking<\/span>/);
    expect(html).toContain('16<span class="vh"> Reels</span>');
    expect(html).toContain('4<span class="vh"> new</span>');
    expect(html).toContain('aria-label="Edit topics"');
    expect(html).toContain('aria-label="Customise"');
  });

  it('shows Removed only when something was removed', () => {
    expect(render(<Rail {...props} />)).not.toContain('Removed');
    expect(render(<Rail {...props} listCounts={{ ...props.listCounts, removed: 2 }} />)).toContain('</svg>Removed</span>');
  });

  it('gives every list an icon', () => {
    const html = render(<Rail {...props} listCounts={{ ...props.listCounts, removed: 2 }} />);
    for (const name of ['New', 'Watched', 'Starred', 'Removed']) expect(html).toContain(`</svg>${name}</span>`);
  });

  it('leaves out a count of nothing', () => {
    expect(render(<Rail {...props} />)).toMatch(/<span class="nm">Study<\/span><\/button>/);
  });

  it('says when collecting is paused', () => {
    const status = {
      counts: { verdicts: {}, total: 3, removed: 0, seen: 3 },
      last_run: null,
      undo_days: 7,
      run: { pending_now: 0, running: true },
    } as unknown as IgDigestStatus;
    expect(render(<Rail {...props} status={status} />)).toContain('Collecting now');
  });
});

describe('Tools', () => {
  const props = { query: '', pin: true, filters: NO_FILTERS, counts: { Gold: 12, Silver: 7, Bronze: 0 }, onQuery: nothing, onSort: nothing, onPin: nothing, onFilters: nothing };

  it('names the current order on the sort button', () => {
    expect(render(<Tools {...props} list="new" sort="best" />)).toContain('Best first');
    expect(render(<Tools {...props} list="watched" sort="recent" />)).toContain('Last watched first');
  });

  it('has a labelled search field and a filter button that counts what is switched off', () => {
    const html = render(<Tools {...props} list="new" sort="best" />);
    expect(html).toContain('type="search"');
    // The "/" key goes to this box.
    expect(html).toContain('data-page-search=""');
    expect(html).toContain('<span class="vh">Search Reels</span>');
    expect(html).toContain('aria-label="Filter"');
    const some = { verdicts: { Gold: true, Silver: false, Bronze: false }, starredOnly: false };
    expect(render(<Tools {...props} list="new" sort="best" filters={some} />)).toContain('aria-label="Filter, 2 in use"');
  });
});

describe('Notice', () => {
  it('gives a next step', () => {
    const html = render(
      <Notice title="Nothing new" action={{ label: 'See 6 watched', onClick: nothing }}>
        Reels you have already opened are under Watched.
      </Notice>,
    );
    expect(html).toContain('<h3>Nothing new</h3>');
    expect(html).toContain('See 6 watched');
  });
});

describe('TopicEditor', () => {
  const save = () => Promise.resolve(true);
  const editor = { topics: DEFAULT_TOPICS, removedTopics: [], counts: { Cooking: 18 }, held: { Cooking: 18 }, onChange: save };

  it('lists removed topics that still hold reels, each with a way back', () => {
    const removedTopics = [
      { key: 'Language', name: 'Languages 語言' },
      { key: 'Empty', name: 'Empty' },
    ];
    const html = render(<TopicEditor {...editor} topics={DEFAULT_TOPICS.filter((t) => t.key !== 'Language')} removedTopics={removedTopics} held={{ Language: 9 }} />);
    expect(html).toContain('<h3>Removed topics</h3>');
    expect(html).toContain('Languages 語言');
    expect(html).toContain('9 Reels');
    expect(html).toContain('aria-label="Put back Languages 語言"');
    // Nothing would come back with an empty one.
    expect(html).not.toContain('Put back Empty');
    expect(render(<TopicEditor {...editor} />)).not.toContain('Removed topics');
  });

  it('lets every topic be renamed, moved and removed, except Other', () => {
    const html = render(<TopicEditor {...editor} />);
    expect(html).toContain('aria-label="Name of topic 1" value="Cooking"');
    expect(html).toContain('aria-label="Move Cooking up"');
    expect(html).toContain('aria-label="Remove Language"');
    expect(html).toContain('>18<');
    // Other is where reels without a topic go, so it stays.
    expect(html).toMatch(/aria-label="Remove Other"[^>]*disabled|disabled[^>]*aria-label="Remove Other"/);
    expect(html).toMatch(/aria-label="Move Cooking up"[^>]*disabled|disabled[^>]*aria-label="Move Cooking up"/);
    expect(html).toContain('deletes nothing');
  });
});

describe('LookPanel', () => {
  const props = {
    look: STANDARD_LOOK,
    topics: DEFAULT_TOPICS,
    removedTopics: [],
    counts: {},
    held: {},
    opener: { current: null },
    onView: nothing,
    onLook: nothing,
    onClose: nothing,
    onChange: () => Promise.resolve(true),
  };

  it('offers each setting as one choice among named options', () => {
    const html = render(<LookPanel {...props} view="look" />);
    expect(html).toContain('role="dialog"');
    expect(html).toContain('aria-label="Customise"');
    for (const word of ['Small', 'Medium', 'Large', 'Tight', 'Roomy', 'Title only', 'Square', 'Top', 'Right', 'Plain', '中文']) expect(html).toContain(word);
    expect(html.match(/type="radio"/g)).toHaveLength(20);
    expect(html.match(/checked=""/g)).toHaveLength(8);
    expect(html).toContain('Back to the standard look');
  });

  it('shows the topic editor in the same panel', () => {
    const html = render(<LookPanel {...props} view="topics" />);
    expect(html).toContain('aria-label="Edit topics"');
    expect(html).toContain('Back to Customise');
  });
});

describe('OpenedReel', () => {
  const props: OpenedReelProps = {
    reel: base,
    topics: DEFAULT_TOPICS,
    layout: READY_LAYOUTS['Text first'],
    fresh: [base, { ...base, id: 'Sample002', title: 'Second' }],
    watched: [{ ...base, id: 'Sample003', title: 'Third', watched: true }],
    undoDays: 7,
    onClose: nothing,
    onOpen: nothing,
    onLayout: nothing,
    onStar: nothing,
    onWatched: nothing,
    onRate: nothing,
    onRemove: nothing,
    onRestore: nothing,
    onRelabel: nothing,
  };

  it('puts the takeaway in both languages above everything else', () => {
    const html = render(<OpenedReel {...props} />);
    expect(html).toContain('<h1 class="ttl" tabindex="-1">Rinse rice for fluffier grains</h1>');
    expect(html).toContain('<strong>surface starch</strong>');
    expect(html).toContain('lang="zh-HK"');
    expect(html).toContain('<strong>表面澱粉</strong>');
    expect(html.indexOf('class="tk"')).toBeLessThan(html.indexOf('Key points'));
    expect(html).toContain('Be careful');
    expect(html).toContain('200 g rice');
    expect(html).toContain('<code');
    expect(html).toContain('Worth watching in full · Collected 1 Nov · From a followed account · Judged from caption, transcript, frames');
    // The title comes first, so Tab from it reaches the rating and the topic.
    expect(html.indexOf('class="ttl"')).toBeLessThan(html.indexOf('<span class="vh">Rating</span>'));
    expect(html).not.toContain(String.fromCharCode(0x2014));
  });

  it('shows the recipe with its two lists apart, and the next step as well', () => {
    const html = render(<OpenedReel {...props} />);
    expect(html).toContain('<p class="recipe-facts">Serves 2 · 20 min</p>');
    expect(html.indexOf('<h4>Ingredients</h4>')).toBeLessThan(html.indexOf('<h4>Steps</h4>'));
    expect(html.indexOf('<h4>Steps</h4>')).toBeLessThan(html.indexOf('<h3>Try this</h3>'));
    expect(html).toContain('Try it tonight.');
    const noRecipe = render(<OpenedReel {...props} reel={{ ...base, recipe: null }} />);
    expect(noRecipe).toContain('<h3>Try this</h3>');
    expect(noRecipe).not.toContain('Ingredients');
  });

  it('leaves the picture out when the reel has none, and links it to Instagram when it has', () => {
    expect(render(<OpenedReel {...props} />)).not.toContain('class="k k-pic"');
    const html = render(<OpenedReel {...props} reel={{ ...base, thumbnail_url: '/v1/igdigest/thumbs/Sample001' }} />);
    expect(html).toMatch(/class="k k-pic"><a class="shot" href="https:\/\/www.instagram.com\/reel\/Sample001\/"/);
  });

  it('links to the original post in a new tab', () => {
    const html = render(<OpenedReel {...props} />);
    expect(html).toContain('href="https://www.instagram.com/reel/Sample001/"');
    expect(html).toContain('target="_blank"');
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain('Open on Instagram');
  });

  it('keeps star, watched, rating and removal within reach as small named icons', () => {
    const html = render(<OpenedReel {...props} />);
    for (const name of ['Star', 'Mark as watched', 'More like this', 'Fewer like this, and remove it', 'Remove']) {
      expect(html).toContain(`aria-label="${name}"`);
      expect(html).toContain(`title="${name}"`);
    }
    expect(html).toMatch(/class="icon" aria-pressed="false" aria-label="Star"/);
    const liked = render(<OpenedReel {...props} reel={{ ...base, watched: true, starred: true, rating: 'up' }} />);
    expect(liked).toContain('aria-label="Mark as new"');
    expect(liked).toMatch(/aria-pressed="true" aria-label="Star" title="Remove the star"/);
    expect(liked).toMatch(/aria-pressed="true" aria-label="More like this"/);
  });

  it('lets the rating and topic be changed, marking the judge’s original', () => {
    const html = render(<OpenedReel {...props} reel={{ ...base, verdict: 'Silver', ai_verdict: 'Gold', category: 'Study', ai_category: 'Cooking' }} />);
    expect(html).toContain('Gold (judge)');
    expect(html).toContain('Cooking (judge)');
    expect(html).toMatch(/<option value="Silver" selected="">Silver<\/option>/);
    expect(html).toMatch(/<option value="Study" selected="">Study<\/option>/);
  });

  it('offers only Restore for a removed reel', () => {
    const html = render(<OpenedReel {...props} reel={{ ...base, removed_at: '2026-12-21T10:00:00' }} fresh={[]} watched={[]} />);
    expect(html).toContain('Restore');
    expect(html).toContain('Deleted for good on 28 Dec');
    expect(html).not.toContain('aria-label="Remove"');
    expect(html).not.toContain('Open on Instagram');
    expect(html.match(/<select[^>]*disabled/g)).toHaveLength(2);
  });

  it('shows the other reels of the topic, with this one marked', () => {
    const html = render(<OpenedReel {...props} />);
    expect(html).toContain('More in Cooking');
    expect(html).toContain('aria-label="Second"');
    expect(html).toContain('aria-label="Third, watched"');
    expect(html.match(/aria-current="true"/g)).toHaveLength(1);
    expect(render(<OpenedReel {...props} fresh={[base]} watched={[]} />)).not.toContain('More in Cooking');
  });

  it('leaves out parts the reel does not have, and parts the user hid', () => {
    const plain = { ...base, insights: [], caution: null, recipe: null, action: null };
    const html = render(<OpenedReel {...props} reel={plain} />);
    expect(html).not.toContain('Key points');
    expect(html).not.toContain('Be careful');
    expect(html).not.toContain('Recipe');
    const hidden = render(<OpenedReel {...props} layout={movePart(props.layout, 'others', 'off', 0)} />);
    expect(hidden).not.toContain('More in Cooking');
  });

  it('shows the next step when there is no recipe', () => {
    const html = render(<OpenedReel {...props} reel={{ ...base, recipe: null }} />);
    expect(html).toContain('Try this');
    expect(html).toContain('Try it tonight.');
  });
});

describe('the address of the page', () => {
  it('reads the list, topic and reel, and falls back to New', () => {
    expect(readPlace(new URLSearchParams('list=watched&topic=Cooking&reel=abc'))).toEqual({ list: 'watched', topic: 'Cooking', reel: 'abc' });
    expect(readPlace(new URLSearchParams('list=nonsense'))).toEqual({ list: 'new', topic: '', reel: '' });
    expect(readPlace(new URLSearchParams(''))).toEqual({ list: 'new', topic: '', reel: '' });
  });
});

describe('ReelTakeaway', () => {
  it('puts the takeaway in English and Chinese before a small link to the reel', () => {
    const html = render(<ReelTakeaway reel={base} onMarkWatched={nothing} />);
    const en = html.indexOf('surface starch');
    const zh = html.indexOf('表面澱粉');
    const link = html.indexOf('href="https://www.instagram.com/reel/Sample001/"');
    expect(en).toBeGreaterThan(-1);
    expect(zh).toBeGreaterThan(en);
    expect(link).toBeGreaterThan(zh);
    expect(html).toContain('Open reel');
    expect(html).toContain('Key points');
    expect(html).toContain('Rinse three times');
    expect(html).toContain('200 g rice');
    expect(html).toContain('Mark watched');
    expect(html).not.toContain(String.fromCharCode(0x2014));
  });

  it('shows only English until the Chinese takeaway arrives, and no watched button once watched', () => {
    const html = render(<ReelTakeaway reel={{ ...base, takeaway_zh: null, watched: true, watched_at: 'x' }} onMarkWatched={nothing} />);
    expect(html).toContain('surface starch');
    expect(html).not.toContain('lang="zh-HK"');
    expect(html).not.toContain('Mark watched');
  });
});

describe('IgDigestHighlights', () => {
  it('lists unwatched reels as buttons that open the takeaway, not Instagram', () => {
    const html = render(
      <IgDigestHighlights reels={[base, { ...base, id: 'Sample002', verdict: 'Silver', title: 'Second' }]} total={5} onOpenAll={nothing} onSelect={nothing} />,
    );
    expect(html).toContain('Reels to watch');
    expect(html).toContain('See all 5');
    expect(html).toContain('aria-haspopup="dialog"');
    expect(html).not.toContain('href="https://www.instagram.com/reel/Sample001/"');
    expect(html).toContain('Silver');
  });

  it('has an empty state', () => {
    expect(render(<IgDigestHighlights reels={[]} total={0} />)).toContain('Nothing new to watch');
  });
});

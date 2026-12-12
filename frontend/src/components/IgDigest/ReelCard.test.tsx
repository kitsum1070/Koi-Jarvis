import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { ReelCard } from './ReelCard';
import { ReelTakeaway } from './ReelTakeaway';
import { IgDigestHighlights } from '../Dashboard/IgDigestCard';
import type { Reel } from '../../lib/igdigest-api';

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
  caution: null,
  recipe: { serves: '2', time: '20 min', ingredients: ['200 g rice'], steps: ['Rinse', 'Simmer'] },
  watch_full: false,
  judged_from: 'caption, transcript, frames',
  thumbnail_url: null,
  source: 'following',
  posted: '2026-10-01',
  duration: 30,
  collected_at: '2026-11-01T09:00:00',
  watched_at: null,
  watched: false,
  removed_at: null,
  rating: null,
};

describe('ReelCard', () => {
  it('links to the original post in a new tab and shows the recipe', () => {
    const html = renderToStaticMarkup(<ReelCard reel={base} />);
    expect(html).toContain('href="https://www.instagram.com/reel/Sample001/"');
    expect(html).toContain('target="_blank"');
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain('Open on Instagram');
    expect(html).toContain('Details and recipe');
    expect(html).toContain('200 g rice');
    expect(html).toContain('Serves 2');
    expect(html).toContain('<strong>surface starch</strong>');
    expect(html).toContain('lang="zh-HK"');
    expect(html).toContain('<strong>表面澱粉</strong>');
    expect(html).toContain('<code');
    expect(html).toContain('Mark watched');
    expect(html).toContain('aria-label="Remove from collection"');
    expect(html).not.toContain(String.fromCharCode(0x2014));
  });

  it('shows rating state and the watched label', () => {
    const html = renderToStaticMarkup(<ReelCard reel={{ ...base, rating: 'up', watched: true, watched_at: 'x' }} />);
    expect(html).toMatch(/aria-label="Thumbs up"[^>]*aria-pressed="true"|aria-pressed="true"[^>]*aria-label="Thumbs up"/);
    expect(html).toContain('Mark unwatched');
    expect(html).toContain('Watched');
  });

  it('offers restore instead of actions for removed reels', () => {
    const html = renderToStaticMarkup(
      <ReelCard reel={{ ...base, removed_at: '2026-11-02T10:00:00', recipe: null }} onRelabel={() => {}} />,
    );
    expect(html).toContain('Restore');
    expect(html).not.toContain('Remove from collection');
    expect(html).not.toContain('Recipe');
    expect(html).not.toContain('<select');
  });

  it('lets the verdict and category be changed, marking the judge’s original', () => {
    const html = renderToStaticMarkup(
      <ReelCard reel={{ ...base, verdict: 'Silver', ai_verdict: 'Gold', ai_category: null }} onRelabel={() => {}} />,
    );
    expect(html).toContain('aria-label="Verdict"');
    expect(html).toContain('aria-label="Category"');
    expect(html).toContain('Gold (judge)');
    expect(html).toContain('Life hacks');
    // Without a handler the labels stay read-only.
    expect(renderToStaticMarkup(<ReelCard reel={base} />)).not.toContain('<select');
  });

  it('shows the takeaways without language tags', () => {
    const html = renderToStaticMarkup(<ReelCard reel={base} />);
    expect(html).not.toMatch(/>EN<|>中</);
  });
});

describe('ReelTakeaway', () => {
  it('puts the takeaway in English and Chinese before a small link to the reel', () => {
    const html = renderToStaticMarkup(<ReelTakeaway reel={base} onMarkWatched={() => {}} />);
    const en = html.indexOf('surface starch');
    const zh = html.indexOf('表面澱粉');
    const link = html.indexOf('href="https://www.instagram.com/reel/Sample001/"');
    expect(en).toBeGreaterThan(-1);
    expect(zh).toBeGreaterThan(en);
    expect(link).toBeGreaterThan(zh);
    expect(html).toContain('Open reel');
    expect(html).toContain('h-6');
    expect(html).toContain('Key points');
    expect(html).toContain('Rinse three times');
    expect(html).toContain('Try this');
    expect(html).toContain('200 g rice');
    expect(html).toContain('Mark watched');
    expect(html).not.toContain(String.fromCharCode(0x2014));
  });

  it('shows only English until the Chinese takeaway arrives, and no watched button once watched', () => {
    const html = renderToStaticMarkup(
      <ReelTakeaway reel={{ ...base, takeaway_zh: null, watched: true, watched_at: 'x' }} onMarkWatched={() => {}} />,
    );
    expect(html).toContain('surface starch');
    expect(html).not.toContain('lang="zh-HK"');
    expect(html).not.toContain('Mark watched');
  });
});

describe('IgDigestHighlights', () => {
  it('lists unwatched reels as buttons that open the takeaway, not Instagram', () => {
    const html = renderToStaticMarkup(
      <IgDigestHighlights reels={[base, { ...base, id: 'Sample002', verdict: 'Silver', title: 'Second' }]} total={5} onOpenAll={() => {}} onSelect={() => {}} />,
    );
    expect(html).toContain('Reels to watch');
    expect(html).toContain('See all 5');
    expect(html).toContain('aria-haspopup="dialog"');
    expect(html).not.toContain('href="https://www.instagram.com/reel/Sample001/"');
    expect(html).toContain('Silver');
  });

  it('has an empty state', () => {
    const html = renderToStaticMarkup(<IgDigestHighlights reels={[]} total={0} />);
    expect(html).toContain('Nothing new to watch');
  });
});

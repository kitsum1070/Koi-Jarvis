// Reads every post Instagram has already loaded into the page's data store,
// plus the post links on the page. Used for DMs and the Saved grid, where no
// scrolling inside the script is needed. Returns {store, media, links}.
() => {
  const envOf = el => {
    const fk = Object.keys(el).find(k => k.startsWith('__reactFiber'));
    for (let f = fk && el[fk], d = 0; f && d < 600; d++, f = f.return) {
      const p = f.memoizedProps;
      if (p && p.environment && p.environment.getStore) return p.environment;
      if (p && p.value && p.value.environment && p.value.environment.getStore) return p.value.environment;
    }
    return null;
  };
  let env = null;
  for (const el of document.querySelectorAll('main *, [role="main"] *, article, video, img')) {
    if ((env = envOf(el))) break;
  }
  const out = {};
  if (env) {
    const src = env.getStore().getSource();
    const deref = v => (v && v.__ref ? src.get(v.__ref) : v);
    const shared = {};
    for (const rid of src.getRecordIDs()) {
      const m = src.get(rid);
      // A reel or post shared in a DM is an attachment card (an "XMA") that
      // only links to the post: target_url plus the creator as its title.
      if (m && typeof m.target_url === 'string') {
        const hit = /instagram\.com\/(reels?|p)\/([A-Za-z0-9_-]{6,})/.exec(m.target_url);
        if (hit && !shared[hit[2]]) {
          shared[hit[2]] = {
            id: hit[2], video: hit[1] !== 'p',
            creator: typeof m.header_title_text === 'string' ? m.header_title_text : null,
            caption: '', posted: null,
          };
        }
        continue;
      }
      if (!m || typeof m.code !== 'string' || !/Media/.test(rid)) continue;
      const user = deref(m.user) || {};
      const cap = deref(m.caption) || {};
      out[m.code] = {
        id: m.code, video: m.media_type === 2,
        creator: user.username || null,
        caption: (cap.text || '').replace(/\s+/g, ' ').slice(0, 300),
        posted: m.taken_at ? new Date(m.taken_at * 1000).toISOString().slice(0, 10) : null,
      };
    }
    // A full media record (with caption and date) wins over the card.
    for (const [code, card] of Object.entries(shared)) if (!out[code]) out[code] = card;
  }
  const links = [...document.querySelectorAll('a[href]')].map(a => a.getAttribute('href'));
  return { store: !!env, media: Object.values(out), links };
}

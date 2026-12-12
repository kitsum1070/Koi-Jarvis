// Runs inside the page after loading https://www.instagram.com/?variant=following
// or https://www.instagram.com/reels/. Scrolls a few reels so Instagram fetches
// more, then reads every fetched video post from the page's own data store.
// It never calls Instagram's private API. Instagram only fetches more while the
// window is drawn, so `drawn` is false when it was hidden and few reels load.
// Each call carries on scrolling, so a second call on the same tab gives more.
// Returns {drawn, reels: [{id, url, creator, caption, posted, views, source}]}
// or {error}.
(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));

  if (document.querySelector('input[name=password]')) return { error: 'logged out' };
  if (/challenge|checkpoint|suspended/.test(location.pathname)) return { error: 'challenge: ' + location.href };

  for (let i = 0; i < 15 && !document.querySelector('svg[aria-label="Like"]'); i++) await sleep(1000);
  const anchor = document.querySelector('svg[aria-label="Like"]');
  if (!anchor) return { error: 'no reels found at ' + location.href };

  // Find the data store before scrolling: scrolled-away posts leave the page.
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
  for (let i = 0; i < 10 && !env; i++) {
    for (const el of document.querySelectorAll('svg[aria-label="Like"], article, video')) if ((env = envOf(el))) break;
    if (!env) await sleep(1000);
  }
  if (!env) return { error: 'page data store not found; Instagram may have changed its page' };

  let frames = 0;
  const tick = () => { frames++; if (frames < 5) requestAnimationFrame(tick); };
  requestAnimationFrame(tick);
  let sc = document.querySelector('video');
  while (sc && sc !== document.body) {
    const cs = getComputedStyle(sc);
    if (/(auto|scroll)/.test(cs.overflowY) && sc.scrollHeight > sc.clientHeight) break;
    sc = sc.parentElement;
  }
  // The Reels tab scrolls inside a container; the home feed scrolls the window.
  const inner = sc && sc !== document.body;
  for (let i = 0; i < 6; i++) {
    if (inner) sc.scrollTop += sc.clientHeight;
    else window.scrollBy(0, innerHeight * 2);
    await sleep(2500 + Math.random() * 1500);
  }
  const drawn = frames > 0;

  const src = env.getStore().getSource();
  const deref = v => (v && v.__ref ? src.get(v.__ref) : v);
  const out = [];
  for (const rid of src.getRecordIDs()) {
    if (!rid.startsWith('XDTMediaDict:')) continue;
    const m = src.get(rid);
    if (!m || typeof m.code !== 'string' || m.media_type !== 2) continue;
    const user = deref(m.user) || {};
    const cap = deref(m.caption) || {};
    out.push({
      id: m.code,
      url: 'https://www.instagram.com/reel/' + m.code + '/',
      creator: user.username || null,
      caption: (cap.text || '').replace(/\s+/g, ' ').slice(0, 300),
      posted: m.taken_at ? new Date(m.taken_at * 1000).toISOString().slice(0, 10) : null,
      views: m.view_count || null,
      source: m.inventory_source || null,
    });
  }
  return { drawn, reels: out };
})()

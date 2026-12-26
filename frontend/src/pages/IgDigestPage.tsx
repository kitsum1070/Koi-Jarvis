import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router';
import '@fontsource-variable/figtree/index.css';
import '@fontsource-variable/noto-sans-hk/index.css';
import '../components/IgDigest/ig-digest.css';
import { Backdrop } from '../components/IgDigest/Backdrop';
import { LookPanel } from '../components/IgDigest/LookPanel';
import { Notice, Rail, Tools } from '../components/IgDigest/Library';
import { OpenedReel } from '../components/IgDigest/OpenedReel';
import { Tile } from '../components/IgDigest/ReelCard';
import { useIgDigest, usePagePrefs } from '../components/IgDigest/useIgDigest';
import type { Reel } from '../lib/igdigest-api';
import { collectionNote } from '../lib/igdigest-status';
import { useAppStore } from '../lib/store';
import {
  LIST_NAMES,
  NO_FILTERS,
  filtersOff,
  listCounts,
  listReelsFor,
  neighbour,
  sortKind,
  topicCounts,
  topicKey,
  topicName,
  verdictCounts,
  type Filters,
  type ListKind,
} from '../lib/igdigest-view';

const PAGE = 60;
const LISTS: ListKind[] = ['new', 'watched', 'starred', 'removed'];
const NOTHING: Record<ListKind, [string, string]> = {
  new: ['Nothing new', 'Reels you have already opened are under Watched.'],
  watched: ['Nothing watched yet', 'A Reel moves here after you open it.'],
  starred: ['Nothing starred yet', 'Press the star on a Reel to keep it here.'],
  removed: ['Nothing removed', 'A removed Reel waits here for a while before it is deleted.'],
};

/** Where the page is, read from the address so Back and reload keep it. */
export function readPlace(params: URLSearchParams): { list: ListKind; topic: string; reel: string } {
  const list = params.get('list') as ListKind;
  return { list: LISTS.includes(list) ? list : 'new', topic: params.get('topic') ?? '', reel: params.get('reel') ?? '' };
}

export function IgDigestPage() {
  const data = useIgDigest();
  const { topics } = data;
  const [prefs, setPrefs] = usePagePrefs();
  const [params, setParams] = useSearchParams();
  const place = readPlace(params);
  const { list } = place;
  const topic = topics.some((t) => t.key === place.topic) ? place.topic : '';
  const [query, setQuery] = useState('');
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [seen, setSeen] = useState<ReadonlySet<string>>(new Set());
  const [shown, setShown] = useState(PAGE);
  const [panel, setPanel] = useState<'look' | 'topics' | null>(null);
  const pane = useRef<HTMLElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const lastOpened = useRef('');

  const go = useCallback(
    (change: Partial<Record<'list' | 'topic' | 'reel', string>>, replace = false) => {
      setParams(
        (old) => {
          const next = new URLSearchParams(old);
          for (const [k, v] of Object.entries(change)) {
            if (v && !(k === 'list' && v === 'new')) next.set(k, v);
            else next.delete(k);
          }
          return next;
        },
        { replace },
      );
    },
    [setParams],
  );

  const kind = sortKind(list);
  const sort = prefs.sort[kind];
  const source = list === 'removed' ? data.removed : (data.reels ?? []);
  const options = useMemo(
    () => ({ list, topics, filters, query, seen, sort, pin: prefs.pin }),
    [list, topics, filters, query, seen, sort, prefs.pin],
  );
  const reels = useMemo(() => listReelsFor(source, { ...options, topic }), [source, options, topic]);
  const perTopic = useMemo(() => topicCounts(source, options), [source, options]);
  const perVerdict = useMemo(() => verdictCounts(source, { ...options, topic }), [source, options, topic]);
  const perList = useMemo(() => listCounts(data.reels ?? [], data.removed), [data.reels, data.removed]);
  const [everyTopic, held] = useMemo(() => {
    const shown: Record<string, number> = {};
    const own: Record<string, number> = {};
    for (const r of data.reels ?? []) {
      shown[topicKey(r, topics)] = (shown[topicKey(r, topics)] ?? 0) + 1;
      own[r.category] = (own[r.category] ?? 0) + 1;
    }
    return [shown, own];
  }, [data.reels, topics]);

  const opened = useMemo(
    () => (place.reel ? ([...(data.reels ?? []), ...data.removed].find((r) => r.id === place.reel) ?? null) : null),
    [place.reel, data.reels, data.removed],
  );

  // Opening a reel counts as watching it. It stays where it was until the user leaves or says otherwise.
  const { markWatched } = data;
  useEffect(() => {
    if (!opened || opened.watched || opened.removed_at || lastOpened.current === opened.id) return;
    lastOpened.current = opened.id;
    setSeen((old) => new Set(old).add(opened.id));
    void markWatched([opened], true);
  }, [opened, markWatched]);
  useEffect(() => {
    if (opened) lastOpened.current = opened.id;
  }, [opened]);

  useEffect(() => {
    setShown(PAGE);
    pane.current?.scrollTo?.({ top: 0 });
  }, [list, topic, query]);

  // Back from a reel: the grid is where it was, with the reel that was open in focus.
  const wasOpen = useRef(false);
  useEffect(() => {
    if (wasOpen.current && !opened && lastOpened.current) {
      document.querySelector<HTMLElement>(`.igd [data-reel="${CSS.escape(lastOpened.current)}"]`)?.focus();
    }
    wasOpen.current = !!opened;
  }, [opened]);

  const open = (reel: Reel) => go({ reel: reel.id }, !!opened);
  const openPanel = (view: 'look' | 'topics') => {
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setPanel(view);
  };
  const closePanel = useCallback(() => {
    setPanel(null);
    opener.current?.focus();
  }, []);
  const unsee = (reel: Reel) => setSeen((old) => new Set([...old].filter((id) => id !== reel.id)));
  // From a tile's menu: the reel is not opened, so nothing here marks it as watched.
  const { markWatched: mark, rate, remove, restore } = data;
  const tileActions = useMemo(
    () => ({
      onWatched: (reel: Reel, watched: boolean) => {
        unsee(reel);
        return mark([reel], watched);
      },
      onRate: rate,
      onRemove: remove,
      onRestore: restore,
    }),
    [mark, rate, remove, restore],
  );
  const close = useCallback(() => go({ reel: '' }), [go]);
  const sameTopic = useMemo(() => {
    if (!opened || opened.removed_at) return { fresh: [], watched: [] };
    const all = listReelsFor(data.reels ?? [], { ...options, list: 'watched', filters: NO_FILTERS, query: '', topic: topicKey(opened, topics) });
    const fresh = listReelsFor(data.reels ?? [], { ...options, list: 'new', filters: NO_FILTERS, query: '', sort: prefs.sort.new, topic: topicKey(opened, topics) });
    return { fresh, watched: all.filter((r) => !seen.has(r.id)) };
  }, [opened, data.reels, options, topics, seen, prefs.sort.new]);

  useEffect(() => {
    if (!opened) return;
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (e.defaultPrevented || target.closest('input, select, textarea, [role="separator"], [role="dialog"]')) return;
      if (e.key === 'Escape') return close();
      if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
      const next = neighbour([...sameTopic.fresh, ...sameTopic.watched], opened.id, e.key === 'ArrowRight' ? 1 : -1);
      if (next) {
        e.preventDefault();
        go({ reel: next.id }, true);
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [opened, sameTopic, close, go]);

  const look = prefs.look;
  const sidebarOpen = useAppStore((state) => state.sidebarOpen);
  const classes = `igd size-${look.size} gap-${look.gap} text-${look.text} corners-${look.corners} ts-${look.ts} look-${look.bg}${sidebarOpen ? '' : ' no-side'}`;
  // The background takes its colours from the opened reel, or from the first ones in the list.
  const backdrop = (opened?.thumbnail_url ? [opened] : reels.length ? reels : source).flatMap((r) => r.thumbnail_url ?? []).slice(0, 10);
  const off = filtersOff(filters, list);
  // Only the ones on screen: a reel opened in another topic is not "here".
  const openedNow = list === 'new' ? reels.filter((r) => r.watched && seen.has(r.id)).length : 0;
  const watchedHere = useMemo(
    () => (list === 'new' ? listReelsFor(source, { ...options, list: 'watched', topic }).length : 0),
    [list, source, options, topic],
  );
  const trouble = collectionNote(data.status);
  const name = topic ? topicName(topic, topics) : 'All topics';

  let body;
  if (data.reels === null && data.error) {
    body = (
      <Notice title="The digest could not be loaded" action={{ label: 'Try again', onClick: () => void data.load() }}>
        Check that Jarvis is running, then try again.
      </Notice>
    );
  } else if (data.reels === null) {
    body = (
      <>
        <p className="vh" role="status">
          Loading Reels
        </p>
        <ul className="grid sk" aria-hidden="true">
          {Array.from({ length: 12 }, (_, i) => (
            <li key={i} className="card">
              <span className="pic" />
              <span className="b1" />
              <span className="b2" />
            </li>
          ))}
        </ul>
      </>
    );
  } else if (!reels.length) {
    const inTopic = topic ? ` in ${name}` : '';
    if (query.trim()) {
      body = (
        <Notice title={`No Reels match “${query.trim()}”`} action={{ label: 'Clear the search', onClick: () => setQuery('') }}>
          Try a shorter word, or look in another list.
        </Notice>
      );
    } else if (off) {
      body = (
        <Notice title="Nothing matches these filters" action={{ label: 'Show everything', onClick: () => setFilters(NO_FILTERS) }}>
          Some ratings are switched off.
        </Notice>
      );
    } else {
      const [title, hint] = NOTHING[list];
      body = (
        <Notice
          title={list === 'new' ? `${title}${inTopic}` : title.replace(' yet', `${inTopic} yet`)}
          action={watchedHere ? { label: `See ${watchedHere} watched${inTopic}`, onClick: () => go({ list: 'watched' }) } : undefined}
        >
          {hint}
        </Notice>
      );
    }
  } else {
    body = (
      <>
        <ul className="grid">
          {reels.slice(0, shown).map((r) => (
            <Tile
              key={r.id}
              reel={r}
              topics={topics}
              seen={list === 'new' && r.watched}
              showTopic={!topic}
              undoDays={list === 'removed' ? (data.status?.undo_days ?? 7) : undefined}
              onOpen={open}
              chinese={look.lang === 'zh'}
              onStar={list === 'removed' ? undefined : data.star}
              actions={tileActions}
            />
          ))}
        </ul>
        {reels.length > shown && (
          <button type="button" className="btn more" onClick={() => setShown((n) => n + PAGE)}>
            Show {Math.min(PAGE, reels.length - shown)} more
          </button>
        )}
      </>
    );
  }

  return (
    <div className={classes}>
      {look.bg === 'glow' && <Backdrop paths={backdrop} />}
      <div className="view">
        {opened ? (
          <OpenedReel
            reel={opened}
            topics={topics}
            layout={prefs.layout}
            fresh={sameTopic.fresh}
            watched={sameTopic.watched}
            undoDays={data.status?.undo_days ?? 7}
            onClose={close}
            onOpen={open}
            onLayout={(layout) => setPrefs({ layout })}
            onStar={data.star}
            onWatched={(reel, watched) => {
              if (!watched) unsee(reel);
              void data.markWatched([reel], watched);
            }}
            onRate={(reel, rating) => void data.rate(reel, rating).then((left) => left && close())}
            onRemove={(reel) => void data.remove(reel).then((left) => left && close())}
            onRestore={(reel) => void data.restore(reel)}
            onRelabel={(reel, labels) => void data.relabel(reel, labels)}
          />
        ) : (
          <div className={`lib pos-${look.pos}`}>
            <Rail
              list={list}
              topic={topic}
              topics={topics}
              listCounts={perList}
              topicCounts={perTopic}
              status={data.status}
              onList={(l) => go({ list: l })}
              onTopic={(key) => go({ topic: key })}
              onEditTopics={() => openPanel('topics')}
              onCustomise={() => openPanel('look')}
            />
            <section className="pane" ref={pane} aria-labelledby="igd-pt">
              <header className="ph">
                <div className="tt">
                  <h2 id="igd-pt" className="pt" tabIndex={-1}>
                    {name}
                  </h2>
                  <p className="sub">
                    {query.trim() ? `${reels.length} found` : list !== 'new' ? LIST_NAMES[list] : null}
                    {!query.trim() && !!topic && watchedHere > 0 && (
                      <button type="button" className="link" onClick={() => go({ list: 'watched' })}>
                        {watchedHere} watched
                      </button>
                    )}
                  </p>
                </div>
                <Tools
                  list={list}
                  query={query}
                  sort={sort}
                  pin={prefs.pin}
                  filters={filters}
                  counts={perVerdict}
                  onQuery={setQuery}
                  onSort={(key) => setPrefs({ sort: { ...prefs.sort, [kind]: key } })}
                  onPin={(pin) => setPrefs({ pin })}
                  onFilters={setFilters}
                />
              </header>
              {trouble && (
                <p className="note" role="status">
                  {trouble.kind === 'sign-in' ? (
                    <span>
                      Collection stopped: {trouble.reason}. Run <code>{trouble.command}</code>
                      {trouble.command.endsWith('--show') ? ' and finish the check in Chrome.' : ' in a terminal.'}
                    </span>
                  ) : (
                    <span>The last collection failed: {trouble.reason}</span>
                  )}
                </p>
              )}
              {list === 'new' && openedNow > 0 && (
                <p className="note" role="status">
                  <span>
                    {openedNow} opened just now. {openedNow > 1 ? 'They stay' : 'It stays'} here until you leave this page.
                  </span>
                  <button type="button" className="link" onClick={() => setSeen(new Set())}>
                    Move {openedNow > 1 ? 'them' : 'it'} to Watched now
                  </button>
                </p>
              )}
              {body}
            </section>
          </div>
        )}
      </div>
      {panel && !opened && (
        <LookPanel
          view={panel}
          look={look}
          topics={topics}
          removedTopics={data.removedTopics}
          counts={everyTopic}
          held={held}
          opener={opener}
          onView={setPanel}
          onLook={(next) => setPrefs({ look: next })}
          onClose={closePanel}
          onChange={data.changeTopics}
        />
      )}
    </div>
  );
}

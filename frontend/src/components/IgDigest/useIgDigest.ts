import { useCallback, useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import {
  DEFAULT_TOPICS,
  changeTopics as postTopicChange,
  fetchIgDigestStatus,
  fetchPagePrefs,
  fetchTopics,
  listAllReels,
  rateReel,
  relabelReel,
  removeReel,
  restoreReel,
  savePagePrefs,
  setWatched,
  starReel,
  type IgDigestStatus,
  type Rating,
  type Reel,
  type Topic,
  type TopicChange,
  type Verdict,
} from '../../lib/igdigest-api';
import { cleanPrefs, type PagePrefs } from '../../lib/igdigest-view';

/** What went wrong, in words. A request that never reached Jarvis says so instead of "Failed to fetch". */
export function problemText(error: unknown, fallback: string): string {
  if (error instanceof TypeError) return `${fallback}: Jarvis is not answering. Check that it is running.`;
  return error instanceof Error && error.message ? error.message : fallback;
}

const say = (error: unknown, fallback: string) => toast.error(problemText(error, fallback));

const localNow = () => {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 19);
};

/** The whole collection, the removed reels, the collector's status, and every change to them. */
export function useIgDigest() {
  const [reels, setReels] = useState<Reel[] | null>(null);
  const [removed, setRemoved] = useState<Reel[]>([]);
  const [status, setStatus] = useState<IgDigestStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [topics, setTopics] = useState<Topic[]>(DEFAULT_TOPICS);
  const [removedTopics, setRemovedTopics] = useState<Topic[]>([]);
  // A reload that started before a change would bring the old state back.
  const changes = useRef(0);

  const refreshStatus = useCallback(() => {
    fetchIgDigestStatus().then(setStatus).catch(() => {});
  }, []);

  const load = useCallback(async () => {
    const before = changes.current;
    try {
      const [kept, gone] = await Promise.all([listAllReels(), listAllReels({ removed: true })]);
      if (changes.current !== before) return;
      setReels(kept);
      setRemoved(gone);
      setError(null);
    } catch (e) {
      if (changes.current === before) setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  const showTopics = useCallback((state: { topics: Topic[]; removed: Topic[] }) => {
    setTopics(state.topics);
    setRemovedTopics(state.removed);
  }, []);

  useEffect(() => {
    const refresh = () => {
      void load();
      refreshStatus();
      fetchTopics()
        .then(showTopics)
        .catch(() => {});
    };
    refresh();
    // A collection can finish, or another window can change the topics, while this one is in the background.
    window.addEventListener('focus', refresh);
    return () => window.removeEventListener('focus', refresh);
  }, [load, refreshStatus, showTopics]);

  const replace = useCallback((updated: Reel) => {
    changes.current += 1;
    setReels((list) => list?.map((r) => (r.id === updated.id ? updated : r)) ?? list);
  }, []);

  const moveToRemoved = useCallback((reel: Reel) => {
    changes.current += 1;
    setReels((list) => list?.filter((r) => r.id !== reel.id) ?? list);
    setRemoved((list) => [reel, ...list.filter((r) => r.id !== reel.id)]);
  }, []);

  /** Shown at once and put back if the server refuses. Returns the ids that changed. */
  const markWatched = useCallback(
    async (list: Reel[], watched: boolean): Promise<string[]> => {
      changes.current += 1;
      const ids = new Set(list.map((r) => r.id));
      const at = watched ? localNow() : null;
      setReels((all) => all?.map((r) => (ids.has(r.id) ? { ...r, watched, watched_at: at } : r)) ?? all);
      const results = await Promise.allSettled(list.map((r) => setWatched(r.id, watched)));
      const failed = new Map<string, Reel>();
      results.forEach((result, i) => {
        if (result.status === 'rejected') failed.set(list[i].id, list[i]);
      });
      changes.current += 1;
      if (failed.size) {
        setReels((all) => all?.map((r) => failed.get(r.id) ?? r) ?? all);
        const first = results.find((r) => r.status === 'rejected');
        say(first?.reason, 'Could not update the reel');
      }
      refreshStatus();
      return list.filter((r) => !failed.has(r.id)).map((r) => r.id);
    },
    [refreshStatus],
  );

  const restore = useCallback(
    async (reel: Reel) => {
      try {
        const back = await restoreReel(reel.id);
        changes.current += 1;
        setRemoved((list) => list.filter((r) => r.id !== back.id));
        setReels((list) => (list ? [...list.filter((r) => r.id !== back.id), back] : list));
        toast.success(`Restored "${reel.title}"`);
        refreshStatus();
      } catch (e) {
        say(e, 'Could not restore the reel');
      }
    },
    [refreshStatus],
  );

  const offerUndo = useCallback(
    (reel: Reel) =>
      toast(`Removed "${reel.title}"`, {
        action: { label: 'Undo', onClick: () => void restore(reel) },
        duration: 8000,
      }),
    [restore],
  );

  /** Resolves to true when the reel left the collection. */
  const remove = useCallback(
    async (reel: Reel): Promise<boolean> => {
      try {
        moveToRemoved((await removeReel(reel.id)).reel);
        offerUndo(reel);
        refreshStatus();
        return true;
      } catch (e) {
        say(e, 'Could not remove the reel');
        return false;
      }
    },
    [moveToRemoved, offerUndo, refreshStatus],
  );

  /** Thumbs down also removes the reel on the server; then this resolves to true. */
  const rate = useCallback(
    async (reel: Reel, rating: Rating): Promise<boolean> => {
      try {
        const updated = await rateReel(reel.id, rating);
        if (!updated.removed_at) {
          replace(updated);
          return false;
        }
        moveToRemoved(updated);
        offerUndo(reel);
        refreshStatus();
        return true;
      } catch (e) {
        say(e, 'Could not save the rating');
        return false;
      }
    },
    [moveToRemoved, offerUndo, refreshStatus, replace],
  );

  const relabel = useCallback(
    async (reel: Reel, labels: { verdict?: Verdict; category?: string }) => {
      try {
        replace(await relabelReel(reel.id, labels));
        refreshStatus();
      } catch (e) {
        say(e, 'Could not change the label');
      }
    },
    [refreshStatus, replace],
  );

  /** Shown at once and put back if the server refuses. */
  const star = useCallback(
    async (reel: Reel, starred: boolean) => {
      replace({ ...reel, starred });
      try {
        replace(await starReel(reel.id, starred));
      } catch (e) {
        replace(reel);
        say(e, 'Could not save the star');
      }
    },
    [replace],
  );

  /** One change to the topics. No reel changes. Resolves to false when the server refuses. */
  const changeTopics = useCallback(
    async (change: TopicChange): Promise<boolean> => {
      try {
        showTopics(await postTopicChange(change));
        return true;
      } catch (e) {
        say(e, 'Could not save the topics');
        // Another window may have changed them; show what the server has.
        fetchTopics()
          .then(showTopics)
          .catch(() => {});
        return false;
      }
    },
    [showTopics],
  );

  return { reels, removed, status, error, topics, removedTopics, load, markWatched, remove, restore, rate, relabel, star, changeTopics };
}

const PREFS_KEY = 'ig-digest-page';

function localPrefs(): PagePrefs {
  try {
    return cleanPrefs(JSON.parse(localStorage.getItem(PREFS_KEY) ?? 'null'));
  } catch {
    return cleanPrefs(null);
  }
}

/**
 * The look, layout and order of the page. Kept on the server so every browser
 * shows the same; the copy in this browser only makes the first paint right.
 */
export function usePagePrefs(): [PagePrefs, (change: Partial<PagePrefs>) => void] {
  const [prefs, setPrefs] = useState<PagePrefs>(localPrefs);
  const latest = useRef(prefs);
  // The settings changed here and not yet sent, as 'pin' or 'look.size'. Only these are saved, so another window's changes to the rest stay.
  const unsent = useRef(new Set<string>());
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const sending = useRef(0);
  const sentAt = useRef(0);

  const send = useCallback(() => {
    clearTimeout(timer.current);
    if (!unsent.current.size) return;
    sentAt.current = Date.now();
    const change: Record<string, unknown> = {};
    for (const path of unsent.current) {
      const [key, part] = path.split('.') as [keyof PagePrefs, string | undefined];
      const value = latest.current[key] as unknown as Record<string, unknown>;
      if (part) change[key] = { ...(change[key] as object), [part]: value[part] };
      else change[key] = value;
    }
    unsent.current = new Set();
    sending.current += 1;
    savePagePrefs(change)
      .catch((e) => say(e, 'Could not save the page settings'))
      .finally(() => {
        sending.current -= 1;
      });
  }, []);

  useEffect(() => {
    const read = () => {
      fetchPagePrefs()
        .then((stored) => {
          // What was just changed here is newer than what the server sent.
          if (unsent.current.size || sending.current || !Object.keys(stored).length) return;
          latest.current = cleanPrefs(stored);
          setPrefs(latest.current);
        })
        .catch(() => {});
    };
    read();
    window.addEventListener('focus', read);
    window.addEventListener('pagehide', send);
    return () => {
      window.removeEventListener('focus', read);
      window.removeEventListener('pagehide', send);
      send();
    };
  }, [send]);

  const change = useCallback(
    (part: Partial<PagePrefs>) => {
      const next = { ...latest.current, ...part };
      for (const key of Object.keys(part) as Array<keyof PagePrefs>) {
        // The look and the sort orders are groups: each value in them is saved on its own.
        if (key === 'look' || key === 'sort') {
          const was = latest.current[key] as unknown as Record<string, unknown>;
          const now = next[key] as unknown as Record<string, unknown>;
          for (const k of Object.keys(now)) if (now[k] !== was[k]) unsent.current.add(`${key}.${k}`);
        } else unsent.current.add(key);
      }
      latest.current = next;
      setPrefs(next);
      try {
        localStorage.setItem(PREFS_KEY, JSON.stringify(next));
      } catch {
        // Private windows may refuse storage; the server copy still holds.
      }
      // A single change is sent at once: a request started as the page closes can be lost.
      // Only a run of changes, such as dragging a column wider, is held back to one every 0.6 s.
      const wait = 600 - (Date.now() - sentAt.current);
      clearTimeout(timer.current);
      if (wait <= 0) send();
      else timer.current = setTimeout(send, wait);
    },
    [send],
  );

  return [prefs, change];
}

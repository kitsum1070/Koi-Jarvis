import { useCallback, useEffect, useState } from 'react';
import type { OwnPlaylist, YouTubeAccount } from '@shared/music';

/** How often to look whether the user is back from Google's page. */
const WAIT_MS = 1500;

export interface YouTube {
  /** Null until known, and with a Jarvis that cannot sign in yet. */
  account: YouTubeAccount | null;
  lists: OwnPlaylist[] | null;
  problem: string;
  signIn: () => Promise<void>;
  signOut: () => Promise<void>;
  /** Fetches the playlists again. */
  load: () => Promise<void>;
  /** Puts a playlist that was just changed back in the list. */
  update: (list: OwnPlaylist) => void;
}

export function useYouTube(up: boolean, problemText: (e: unknown) => string): YouTube {
  const [account, setAccount] = useState<YouTubeAccount | null>(null);
  const [lists, setLists] = useState<OwnPlaylist[] | null>(null);
  const [problem, setProblem] = useState('');
  const api = window.buddy.music.account;

  const load = useCallback(async () => {
    setProblem('');
    try {
      setLists(await api.playlists());
      setAccount(await api.status());
    } catch (e) {
      setProblem(problemText(e));
      // The sign-in may have run out, which the account says.
      setAccount(await api.status().catch(() => null));
    }
  }, [api, problemText]);

  useEffect(() => {
    if (!up) return;
    api.status().then(setAccount, () => setAccount(null));
  }, [api, up]);

  const waiting = !!account?.waiting;
  useEffect(() => {
    if (!waiting) return;
    const timer = window.setInterval(() => {
      api.status().then(setAccount, () => {});
    }, WAIT_MS);
    return () => window.clearInterval(timer);
  }, [api, waiting]);

  const signedIn = !!account?.signedIn;
  useEffect(() => {
    if (signedIn) void load();
    else setLists(null);
  }, [signedIn, load]);

  return {
    account,
    lists,
    problem: problem || account?.problem || '',
    signIn: async () => {
      setProblem('');
      try {
        await api.signIn();
        setAccount(await api.status());
      } catch (e) {
        setProblem(problemText(e));
      }
    },
    signOut: async () => {
      try {
        setAccount(await api.signOut());
        setProblem('');
      } catch (e) {
        setProblem(problemText(e));
      }
    },
    load,
    update: (list) =>
      setLists((all) => all?.map((l) => (l.link === list.link ? { ...l, ...list } : l)) ?? null),
  };
}

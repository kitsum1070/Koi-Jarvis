import { useEffect } from 'react';
import { toast } from 'sonner';
import { leavePage, loadChats, onChatsMoved } from '../lib/chats';

const count = (n: number) => (n === 1 ? '1 chat' : `${n} chats`);

onChatsMoved(({ moved, refused }) => {
  if (moved) {
    toast.success(`Jarvis now keeps your chats. ${count(moved)} came over from this browser. See Settings > Data.`, { duration: 12_000 });
  }
  if (refused.length) {
    toast.error(`${count(refused.length)} could not be moved. See Settings > Data.`, { duration: Infinity });
  }
});

/** Loads the chats, follows what other tabs and browsers change, and saves before the page closes. */
export function useChats(server: string, key: string): void {
  useEffect(() => {
    void loadChats();
    const onVisibility = () => {
      if (document.visibilityState === 'hidden') leavePage();
      else void loadChats();
    };
    const onFocus = () => { void loadChats(); };
    window.addEventListener('focus', onFocus);
    window.addEventListener('pagehide', leavePage);
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      window.removeEventListener('focus', onFocus);
      window.removeEventListener('pagehide', leavePage);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [server, key]);
}

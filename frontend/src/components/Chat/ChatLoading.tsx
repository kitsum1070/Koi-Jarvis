import { useEffect, useState } from 'react';
import { retryChats } from '../../lib/chats';
import { useAppStore } from '../../lib/store';

/** In place of a chat whose messages are not here yet, or could not be read. */
export function ChatLoading({ failed }: { failed: boolean }) {
  const problem = useAppStore((s) => s.chatsProblem);
  // Jarvis usually answers at once, and a text that only flashes up is in the way.
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), 300);
    return () => clearTimeout(timer);
  }, []);
  return (
    <div role="status" className="flex flex-col items-center justify-center h-full px-4 text-sm text-center text-[var(--color-text-secondary)]">
      {failed ? <>
        <p className="max-w-sm">This chat cannot be shown right now. {problem}</p>
        <button type="button" onClick={retryChats} className="mt-3 underline cursor-pointer text-[var(--color-accent)]">Try again</button>
      </> : slow && <p>Opening the chat...</p>}
    </div>
  );
}

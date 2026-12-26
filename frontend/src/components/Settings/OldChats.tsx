import { useState } from 'react';
import { exportOldCopy } from '../../lib/conversation-files';
import { loadChats } from '../../lib/chats';
import { checkOldCopy, deleteOldCopy, hasOldCopy, moveAgain, type OldCopyCheck } from '../../lib/old-chats';
import { ChatChangeDialog } from '../Chat/ChatChangeDialog';

const chats = (n: number) => (n === 1 ? '1 chat' : `${n} chats`);
const messages = (n: number) => (n === 1 ? '1 message' : `${n} messages`);
/** More titles than this are only counted. */
const TITLES = 5;

export function describeCheck({ chats: all, messages: total, deleted, missing }: OldCopyCheck): string {
  if (missing.length) {
    const named = missing.slice(0, TITLES).map((title) => `“${title}”`).join(', ');
    const more = missing.length > TITLES ? ` and ${missing.length - TITLES} more` : '';
    return `Jarvis does not have all of ${chats(missing.length)}: ${named}${more}. Keep this copy, and move the chats again.`;
  }
  if (!all) return 'There are no chats in this copy.';
  const since = deleted ? ` You have deleted ${deleted === all ? 'all' : deleted} of these chats since, and they stay deleted.` : '';
  return deleted === all ? since.trim() : `Jarvis has everything in this copy: ${chats(all)} with ${messages(total)}.${since}`;
}

/** The copy of the chats that stays in this browser until the user has compared and deleted it. */
export function OldChats() {
  const [there, setThere] = useState(hasOldCopy);
  const [check, setCheck] = useState<OldCopyCheck | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [asked, setAsked] = useState(false);
  const [done, setDone] = useState(false);

  if (!there) return done ? <p role="status" className="text-sm mt-2">The older copy is deleted. Jarvis keeps your chats.</p> : null;

  const compare = async (again: boolean) => {
    setBusy(true);
    setError('');
    setCheck(null);
    try {
      if (again) {
        moveAgain();
        await loadChats();
      }
      setCheck(await checkOldCopy());
    } catch (e) {
      setError(e instanceof Error ? e.message : 'The copy could not be compared.');
    }
    setBusy(false);
  };

  return (
    <div className="pt-3 text-sm">
      <h4 className="font-medium">Older copy in this browser</h4>
      <p className="text-xs mt-1 text-[var(--color-text-secondary)]">
        This browser kept your chats before Jarvis did. They were copied to Jarvis, and this copy stays until you delete it. New chats are not added to it.
      </p>
      <div role="status">
        {busy && <p className="mt-2">Comparing every message...</p>}
        {check && <p className="mt-2">{describeCheck(check)}</p>}
      </div>
      {error && <p role="alert" className="mt-2 text-[var(--color-error)]">{error}</p>}
      <div className="flex flex-wrap gap-2 mt-2">
        <button type="button" disabled={busy} onClick={() => void compare(false)} className="jarvis-button">Compare with Jarvis</button>
        {!!check?.missing.length && <button type="button" disabled={busy} onClick={() => void compare(true)} className="jarvis-button">Move them again</button>}
        <button type="button" disabled={busy} onClick={exportOldCopy} className="jarvis-button">Export this copy</button>
        {check && !check.missing.length && <button type="button" onClick={() => setAsked(true)} className="jarvis-button danger">Delete this copy</button>}
      </div>
      {asked && <ChatChangeDialog title="Delete the older copy?" confirmLabel="Delete copy"
        description="This deletes only the copy in this browser. Your chats stay with Jarvis."
        onCancel={() => setAsked(false)} onConfirm={() => {
          deleteOldCopy();
          setAsked(false);
          setDone(true);
          setThere(false);
        }} />}
    </div>
  );
}

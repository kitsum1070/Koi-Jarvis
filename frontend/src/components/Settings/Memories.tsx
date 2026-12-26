import { memo, useCallback, useEffect, useId, useRef, useState } from 'react';
import { Trash2 } from 'lucide-react';
import {
  countMemories, deleteMemory, fetchMemories, MemoryGoneError, plural, searchMemories, shortText, withoutMemory,
  type Memories, type Memory, type MemoryGroup, type MemoryPlace,
} from '../../lib/memories';
import { ChatChangeDialog } from '../Chat/ChatChangeDialog';

const PLACES: Record<MemoryPlace, { title: string; note: string }> = {
  learned: { title: 'Learned from chats', note: 'Picked up by Jarvis. One you delete is not learned again in the same words.' },
  saved: { title: 'Saved text', note: 'Saved by Jarvis during a chat, or by you with Store Text on the Data Sources page.' },
  profile: { title: 'About you', note: 'Kept in USER.md and read before every reply.' },
  notes: { title: 'Notes', note: 'Kept in MEMORY.md and read before every reply.' },
};
/** Fewer memories than this fit on a screen without searching. */
const SEARCH_FROM = 8;
const LONG_TEXT = 280;
// Made once: making one for every row took most of the time of drawing a long list.
const DAY = new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'long', year: 'numeric' });

const message = (error: unknown) => error instanceof Error ? error.message : String(error);
const buttonId = (place: MemoryPlace, id: string) => `delete-${place}-${id}`;

interface Chosen { place: MemoryPlace; memory: Memory }

/** Everything Jarvis remembers, loaded from the server, with a way to delete each one. */
export function MemoryList({ usedInChat }: { usedInChat: boolean }) {
  const [memories, setMemories] = useState<Memories | null>(null);
  const [loadError, setLoadError] = useState('');
  const [query, setQuery] = useState('');
  const [chosen, setChosen] = useState<Chosen | null>(null);
  const [deleting, setDeleting] = useState('');
  const [deleteError, setDeleteError] = useState<{ id: string; text: string } | null>(null);
  const [notice, setNotice] = useState('');
  const [focusId, setFocusId] = useState('');
  const latest = useRef(0);
  // Read by `choose`, which must stay the same function so that rows are not drawn again.
  const busy = useRef(false);
  busy.current = deleting !== '';
  const choose = useCallback((place: MemoryPlace, memory: Memory) => {
    if (!busy.current) setChosen({ place, memory });
  }, []);

  const load = useCallback(async () => {
    const request = ++latest.current;
    try {
      const next = await fetchMemories();
      if (request !== latest.current) return;
      setMemories(next);
      setLoadError('');
    } catch (error) {
      if (request === latest.current) setLoadError(message(error));
    }
  }, []);

  useEffect(() => {
    void load();
    const onFocus = () => { void load(); };
    window.addEventListener('focus', onFocus);
    return () => {
      window.removeEventListener('focus', onFocus);
      ++latest.current;
    };
  }, [load]);

  // The deleted row takes the focused button with it, so move to a neighbour.
  useEffect(() => {
    if (!focusId) return;
    (document.getElementById(focusId) ?? document.getElementById('memories-status'))?.focus();
    setFocusId('');
  }, [focusId]);

  const remove = async ({ place, memory }: Chosen) => {
    setChosen(null);
    if (deleting || !memories) return;
    const shown = searchMemories(memories.places, query)
      .flatMap((group) => group.memories.map((item) => buttonId(group.place, item.id)));
    const own = buttonId(place, memory.id);
    const position = shown.indexOf(own);
    setDeleting(own);
    setDeleteError(null);
    setNotice('');
    // A list requested before the delete would bring the memory back.
    ++latest.current;
    try {
      await deleteMemory(place, memory.id);
      setNotice('Memory deleted.');
    } catch (error) {
      if (!(error instanceof MemoryGoneError)) {
        setDeleteError({ id: own, text: message(error) });
        setDeleting('');
        return;
      }
      setNotice(error.message);
    }
    ++latest.current;
    setMemories((current) => current && withoutMemory(current, place, memory.id));
    setDeleting('');
    setFocusId(shown[position + 1] ?? shown[position - 1] ?? 'memories-status');
  };

  return <>
    <MemoryListView
      memories={memories}
      loadError={loadError}
      query={query}
      usedInChat={usedInChat}
      deleting={deleting}
      deleteError={deleteError}
      notice={notice}
      onRetry={() => { setLoadError(''); void load(); }}
      onSearch={(text) => { setQuery(text); setNotice(''); }}
      onDelete={choose}
    />
    {chosen && <ChatChangeDialog title="Delete this memory?" confirmLabel="Delete memory"
      description={`“${shortText(chosen.memory.text, 200)}” This cannot be undone.`}
      onCancel={() => setChosen(null)} onConfirm={() => void remove(chosen)} />}
  </>;
}

export function MemoryListView({
  memories, loadError, query, usedInChat, deleting, deleteError, notice, onRetry, onSearch, onDelete,
}: {
  memories: Memories | null;
  loadError: string;
  query: string;
  /** The browser's own switch for using memories in Chat. */
  usedInChat: boolean;
  /** Id of the delete button that is busy. */
  deleting: string;
  deleteError: { id: string; text: string } | null;
  notice: string;
  onRetry: () => void;
  onSearch: (text: string) => void;
  onDelete: (place: MemoryPlace, memory: Memory) => void;
}) {
  const retry = <button type="button" className="jarvis-button" onClick={onRetry}>Try again</button>;
  if (!memories) {
    return (
      <div className="jarvis-settings-card text-sm">
        {loadError
          ? <div className="flex flex-wrap items-center justify-between gap-3"><p role="alert">{loadError}</p>{retry}</div>
          : <p role="status">Loading memories...</p>}
      </div>
    );
  }
  const total = countMemories(memories);
  const complete = memories.places.every((group) => group.readable);
  const searching = query.trim() !== '';
  const groups = searchMemories(memories.places, query);
  const found = groups.reduce((sum, group) => sum + group.memories.length, 0);
  return (
    <>
      <div className="jarvis-tools-note">
        <p>
          Once you delete a memory, the next reply no longer uses it. Chats, logs and backups that mention it are
          not changed, so Jarvis can still read it in a chat you continue.
        </p>
        {!memories.learning && <p>
          Jarvis is not learning from your chats. To change that, set <code>enabled = true</code> under{' '}
          <code>[memory]</code> in config.toml, then restart Jarvis.
        </p>}
        {loadError && <div className="flex flex-wrap items-center gap-3">
          <p role="alert" className="text-[var(--color-error)]">This list may be out of date. {loadError}</p>{retry}
        </div>}
        {(total >= SEARCH_FROM || searching) && <input type="search" className="jarvis-field" data-page-search=""
          aria-label="Search memories" placeholder="Search memories" value={query} onChange={(event) => onSearch(event.target.value)} />}
        <p id="memories-status" role="status" tabIndex={-1} className={notice || searching ? undefined : 'sr-only'}>
          {notice || (searching ? (found ? `${plural(found, 'memory matches', 'memories match')}.` : 'No memories match.') : '')}
        </p>
      </div>
      {total === 0 && complete && !searching && <section className="jarvis-settings-card text-sm" aria-label="No memories">
        <p>Jarvis has no memories of you.</p>
        <p className="text-[var(--color-text-secondary)]">
          {memories.learning ? 'It adds some as you chat. ' : ''}You can store text yourself with Store Text on the Data Sources page.
        </p>
      </section>}
      {groups.map((group) => <Group key={group.place} group={group} retry={retry} deleting={deleting} deleteError={deleteError}
        usedInChat={usedInChat || group.place === 'profile' || group.place === 'notes'} onDelete={onDelete} />)}
      {memories.files.length > 0 && <Files files={memories.files} hidden={searching} />}
      <p className="jarvis-memory-note">Uploads and connected apps are on the Data Sources page and are not listed here.</p>
    </>
  );
}

/** Hidden during a search, not taken away, so that a long list is not built again for every search. */
const Files = memo(function Files({ files, hidden }: { files: Memories['files']; hidden: boolean }) {
  return (
    <section className="jarvis-settings-card" aria-label="Text from files" hidden={hidden}>
      <div className="jarvis-settings-card-head"><h3>Text from files</h3></div>
      <p className="jarvis-memory-note">Jarvis can also look things up in files you added. Their text is not listed here.</p>
      <ul>
        {files.map((file) => <li key={file.name} className="jarvis-memory">
          <p>{file.name}</p><small>{plural(file.passages, 'passage', 'passages')}</small>
        </li>)}
      </ul>
    </section>
  );
});

function Group({ group, usedInChat, retry, deleting, deleteError, onDelete }: {
  group: MemoryGroup;
  usedInChat: boolean;
  retry: React.ReactNode;
  deleting: string;
  deleteError: { id: string; text: string } | null;
  onDelete: (place: MemoryPlace, memory: Memory) => void;
}) {
  const { title, note } = PLACES[group.place];
  if (group.readable && group.memories.length === 0) return null;
  return (
    <section className="jarvis-settings-card" aria-label={title}>
      <div className="jarvis-settings-card-head">
        <h3>{title}</h3>
        {group.readable && !group.in_use ? <span>Not added to replies</span>
          : group.readable && !usedInChat && <span>Not used in Chat in this browser</span>}
      </div>
      <p className="jarvis-memory-note">{note}</p>
      {group.read_in_part && <p className="jarvis-memory-note jarvis-memory-held">This file is too long to use in full, so replies see only part of it.</p>}
      {group.readable
        ? <ul>{group.memories.map((memory) => {
            const id = buttonId(group.place, memory.id);
            return <Row key={memory.id} id={id} place={group.place} memory={memory} busy={deleting === id}
              error={deleteError?.id === id ? deleteError.text : ''} onDelete={onDelete} />;
          })}</ul>
        : <div className="flex flex-wrap items-center justify-between gap-3 text-sm mt-2">
            <p role="alert">Jarvis could not read these.</p>{retry}
          </div>}
    </section>
  );
}

/** Drawn again only when something about this memory changes, not on every key of a search. */
const Row = memo(function Row({ id, place, memory, busy, error, onDelete }: {
  id: string;
  place: MemoryPlace;
  memory: Memory;
  busy: boolean;
  error: string;
  onDelete: (place: MemoryPlace, memory: Memory) => void;
}) {
  const [open, setOpen] = useState(false);
  const textId = useId();
  const long = memory.text.length > LONG_TEXT;
  const date = memory.created_at === null ? '' : DAY.format(new Date(memory.created_at * 1000));
  return (
    <li className="jarvis-memory">
      <div className="min-w-0">
        <p id={textId}>{long && !open ? shortText(memory.text, LONG_TEXT) : memory.text}</p>
        {long && <button type="button" className="underline cursor-pointer text-[var(--color-accent)]" aria-expanded={open}
          aria-controls={textId} onClick={() => setOpen(!open)}>{open ? 'Show less' : 'Show all'}</button>}
        {date && <small>{date}</small>}
        {memory.held_back && <small className="jarvis-memory-held">Held back: the text looked unsafe, so replies do not use it.</small>}
        {error && <p role="alert" className="text-[var(--color-error)]">{error}</p>}
      </div>
      <button id={id} type="button" className="jarvis-button" aria-disabled={busy || undefined}
        aria-label={`Delete memory: ${shortText(memory.text)}`} onClick={() => onDelete(place, memory)}>
        <Trash2 size={14} aria-hidden="true" /> {busy ? 'Deleting...' : 'Delete'}
      </button>
    </li>
  );
});

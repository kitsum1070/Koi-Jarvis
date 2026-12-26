import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Archive, RotateCw, Trash2, Undo2 } from 'lucide-react';
import {
  cancelRestore, deleteBackup, fetchBackups, fileSize, inWords, makeBackup, requestRestore, timeInSentence,
  type Backup, type BackupKind, type Backups as BackupsState, type RestoreResult,
} from '../../lib/backups';
import { reminderTime } from '../../lib/daily-api';
import { ChatChangeDialog } from '../Chat/ChatChangeDialog';
import { RestartButton } from './Restart';

const KINDS: Record<BackupKind, string> = {
  daily: 'Daily',
  manual: 'Made by you',
  'before-restore': 'Made before a restore',
};
/** More than this are shown only when asked for. */
const SHOWN = 5;
/** How long the last restore is mentioned, in seconds. */
const RESULT_SHOWN = 7 * 24 * 60 * 60;
const STATUS_ID = 'backups-status';

const message = (error: unknown) => error instanceof Error ? error.message : String(error);
const deleteId = (id: string) => `delete-backup-${id}`;

interface Asked { action: 'restore' | 'delete'; backup: Backup }

/** Backups of the server's data: when, what is in them, and putting one back. */
export function Backups() {
  const [state, setState] = useState<BackupsState | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState('');
  const [asked, setAsked] = useState<Asked | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [focusId, setFocusId] = useState('');
  const working = useRef(false);
  const latest = useRef(0);

  const load = useCallback(async () => {
    if (working.current) return;
    const own = ++latest.current;
    try {
      const next = await fetchBackups();
      if (own !== latest.current) return;
      setState(next);
      setError('');
    } catch (e) {
      if (own === latest.current) setError(message(e));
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

  // The button that was pressed is gone, so the keyboard needs another place.
  useEffect(() => {
    if (!focusId) return;
    (document.getElementById(focusId) ?? document.getElementById(STATUS_ID))?.focus();
    setFocusId('');
  }, [focusId]);

  const run = async (name: string, request: () => Promise<BackupsState>, done: string, focus = '') => {
    if (working.current) return;
    working.current = true;
    const own = ++latest.current;
    setBusy(name);
    setError('');
    setNotice('');
    try {
      const next = await request();
      if (own !== latest.current) return;
      setState(next);
      setNotice(done);
      setFocusId(focus);
    } catch (e) {
      if (own === latest.current) setError(message(e));
    } finally {
      working.current = false;
      setBusy('');
    }
  };

  const remove = (backup: Backup) => {
    setAsked(null);
    const ids = (state?.backups ?? []).slice(0, showAll ? undefined : SHOWN).map((item) => item.id);
    const position = ids.indexOf(backup.id);
    const next = ids[position + 1] ?? ids[position - 1];
    void run(backup.id, () => deleteBackup(backup.id), 'Backup deleted.', next ? deleteId(next) : STATUS_ID);
  };

  return <>
    <BackupsView
      state={state}
      error={error}
      busy={busy}
      notice={notice}
      showAll={showAll}
      onRetry={() => { setError(''); void load(); }}
      onMake={() => void run('make', makeBackup, 'Backup made.')}
      onAsk={(action, backup) => { if (!working.current) setAsked({ action, backup }); }}
      onCancelRestore={() => void run('cancel', cancelRestore, 'The restore is cancelled.', STATUS_ID)}
      onShowAll={() => setShowAll(true)}
    />
    {asked?.action === 'restore' && state && <RestoreDialog
      backup={asked.backup}
      parts={state.parts}
      onCancel={() => setAsked(null)}
      onConfirm={(parts) => {
        setAsked(null);
        void run(asked.backup.id, () => requestRestore(asked.backup.id, parts), '', STATUS_ID);
      }}
    />}
    {asked?.action === 'delete' && <ChatChangeDialog title="Delete this backup?" confirmLabel="Delete backup"
      description={`The backup from ${timeInSentence(asked.backup.created_at)} is deleted for good. What Jarvis uses now is not changed.`}
      onCancel={() => setAsked(null)} onConfirm={() => remove(asked.backup)} />}
  </>;
}

export function RestoreDialog({ backup, parts, onCancel, onConfirm }: {
  backup: Backup;
  parts: BackupsState['parts'];
  onCancel: () => void;
  onConfirm: (parts: string[]) => void;
}) {
  const offered = parts.filter((part) => backup.parts.includes(part.id));
  const [left, setLeft] = useState<string[]>([]);
  const [none, setNone] = useState(false);
  const errorId = useId();
  const chosen = offered.filter((part) => !left.includes(part.id)).map((part) => part.id);
  return (
    <ChatChangeDialog title={`Restore the backup from ${timeInSentence(backup.created_at)}?`} confirmLabel="Restore"
      description="The parts you choose go back to how they were then. What you added or changed since is taken out, but Jarvis backs it up first. Sign-ins and keys stay as they are now. It happens when Jarvis next starts."
      onCancel={onCancel} onConfirm={() => { if (chosen.length) onConfirm(chosen); else setNone(true); }}>
      <fieldset className="min-w-0" aria-describedby={none ? errorId : undefined}>
        <legend className="mb-1 font-medium">Parts to restore</legend>
        {offered.map((part) => (
          <label key={part.id} className="flex items-center gap-2 py-1.5 cursor-pointer">
            <input type="checkbox" checked={!left.includes(part.id)} className="size-4 flex-none accent-[var(--color-accent)]"
              onChange={(event) => {
                setNone(false);
                setLeft(event.target.checked ? left.filter((id) => id !== part.id) : [...left, part.id]);
              }} />
            {part.label}
          </label>
        ))}
        {chosen.includes('chats') && <p className="text-[var(--color-text-secondary)]">
          Chats are different: those you deleted since come back, and newer ones stay.
        </p>}
        {none && <p id={errorId} role="alert" className="text-[var(--color-error)]">Choose at least one part.</p>}
      </fieldset>
      {backup.damaged.length > 0 && <p>Not in this backup, because it was damaged: {backup.damaged.join(', ')}.</p>}
    </ChatChangeDialog>
  );
}

const quiet = 'text-[0.8125rem] text-[var(--color-text-secondary)]';

export function BackupsView({
  state, error, busy, notice, showAll, onRetry, onMake, onAsk, onCancelRestore, onShowAll,
}: {
  state: BackupsState | null;
  error: string;
  /** 'make', 'cancel', the id of the backup being changed, or nothing. */
  busy: string;
  notice: string;
  showAll: boolean;
  onRetry: () => void;
  onMake: () => void;
  onAsk: (action: Asked['action'], backup: Backup) => void;
  onCancelRestore: () => void;
  onShowAll: () => void;
}) {
  if (!state) {
    return (
      <Card>
        {error
          ? <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
              <p role="alert">{error}</p>
              <button type="button" className="jarvis-button" onClick={onRetry}>Try again</button>
            </div>
          : <p role="status" className="text-sm">Loading backups...</p>}
      </Card>
    );
  }
  const newest = state.backups[0];
  const shown = showAll ? state.backups : state.backups.slice(0, SHOWN);
  const waitingFor = state.backups.find((backup) => backup.id === state.waiting?.backup_id);
  const labels = (ids: string[]) => state.parts.filter((part) => ids.includes(part.id)).map((part) => part.label);
  return (
    <Card>
      <div className="jarvis-settings-row">
        <div className="min-w-0">
          <div>{newest ? `Last backup: ${timeInSentence(newest.created_at)}` : 'No backup yet'}</div>
          <div className="text-[var(--color-text-secondary)]">
            {state.automatic
              ? `Jarvis makes one a day while it is running and keeps the last ${state.keep}.`
              : <>Daily backups are off. To turn them on, set <code>automatic = true</code> under <code>[backup]</code> in config.toml.</>}
          </div>
        </div>
        <div className="jarvis-settings-control">
          <button type="button" className="jarvis-button" aria-disabled={busy !== '' || undefined} onClick={onMake}>
            <Archive size={14} aria-hidden="true" /> {busy === 'make' ? 'Backing up...' : 'Back up now'}
          </button>
        </div>
      </div>

      <div id={STATUS_ID} tabIndex={-1} className="flex flex-col gap-2 text-sm">
        <div role="status" className="flex flex-col gap-2">
          {notice && <p className="pt-2">{notice}</p>}
          {state.waiting && <p className="jarvis-tools-restart mt-2">
            <RotateCw size={15} aria-hidden="true" className="flex-none" />
            <span>
              Restart Jarvis to restore {waitingFor?.parts.length === state.waiting.parts.length
                ? 'everything' : inWords(labels(state.waiting.parts))} from {waitingFor
                ? `the backup made ${timeInSentence(waitingFor.created_at)}` : 'a backup'}. Nothing has changed yet.
            </span>
          </p>}
        </div>
        {state.waiting && <div className="flex flex-wrap gap-2">
          <RestartButton />
          <button type="button" className="jarvis-button" aria-disabled={busy !== '' || undefined}
            onClick={onCancelRestore}>Cancel the restore</button>
        </div>}
        {error && <p role="alert" className="pt-2 text-[var(--color-error)]">{error}</p>}
        {state.problem && <p role="alert" className="pt-2 text-[var(--color-error)]">
          The last daily backup failed ({timeInSentence(state.problem.at)}). {state.problem.message}
        </p>}
        {state.last_restore && !state.waiting && Date.now() / 1000 - state.last_restore.at < RESULT_SHOWN && <LastRestore result={state.last_restore} backups={state.backups} />}
      </div>

      {shown.length > 0 && <ul aria-label="Backups">
        {shown.map((backup) => {
          const when = timeInSentence(backup.created_at);
          return (
            <li key={backup.id} className="jarvis-settings-row">
              <div className="min-w-0">
                <div>{reminderTime(backup.created_at)}</div>
                <div className="text-[var(--color-text-secondary)]">
                  {KINDS[backup.kind]}, {fileSize(backup.size)}
                  {backup.damaged.length > 0 && `. Without ${inWords(backup.damaged)}, which was damaged`}
                </div>
              </div>
              <div className="jarvis-settings-control flex flex-wrap gap-2">
                <button type="button" className="jarvis-button" aria-label={`Restore the backup from ${when}`}
                  aria-disabled={busy !== '' || undefined} onClick={() => onAsk('restore', backup)}>
                  <Undo2 size={14} aria-hidden="true" /> {busy === backup.id ? 'Working...' : 'Restore'}
                </button>
                <button type="button" id={deleteId(backup.id)} className="jarvis-button" aria-label={`Delete the backup from ${when}`}
                  aria-disabled={busy !== '' || undefined} onClick={() => onAsk('delete', backup)}>
                  <Trash2 size={14} aria-hidden="true" /> Delete
                </button>
              </div>
            </li>
          );
        })}
      </ul>}
      {shown.length < state.backups.length && <button type="button" className="jarvis-button mt-2" onClick={onShowAll}>
        Show all {state.backups.length} backups
      </button>}

      <dl className={`${quiet} mt-3 flex flex-col gap-2`}>
        <div>
          <dt className="font-semibold text-[var(--color-text)]">In a backup</dt>
          <dd>{inWords(state.parts.map((part) => part.label))}. A chat or memory you delete stays in older backups: in daily ones for up to {state.keep} days if Jarvis runs every day, and in the others until those are deleted.</dd>
        </div>
        <div>
          <dt className="font-semibold text-[var(--color-text)]">Not in a backup</dt>
          <dd>
            Koi's own settings. Koi keeps no chats that could be backed up.
            Saved sign-ins, keys and messaging connections are left out, and a restore keeps the ones Jarvis has now.
            Uploads, text from connected apps and IG Digest pictures are left out too.
          </dd>
        </div>
        <div>
          <dt className="font-semibold text-[var(--color-text)]">Where they are</dt>
          <dd>
            On the computer Jarvis runs on, in <code className="[overflow-wrap:anywhere]">{state.folder}</code>. They do not help if that disk fails or is lost, so
            copy the folder somewhere else from time to time.
          </dd>
        </div>
      </dl>
    </Card>
  );
}

function LastRestore({ result, backups }: { result: RestoreResult; backups: Backup[] }) {
  const from = result.backup_created_at === undefined ? 'a backup' : `the backup made ${timeInSentence(result.backup_created_at)}`;
  if (!result.ok) {
    return <p role="alert" className="pt-2 text-[var(--color-error)]">
      Jarvis could not restore {from}, so your data is as it was. {result.message}
    </p>;
  }
  const safety = backups.find((backup) => backup.id === result.safety_id);
  return (
    <div className={`${quiet} pt-2`}>
      <p>
        Last restore: {timeInSentence(result.at)}, from {from}.
        {safety && ` To undo it, restore the one made just before it, ${timeInSentence(safety.created_at)}.`}
      </p>
      {!!result.keys_missing?.length && <p className="text-[var(--color-text)]">Enter these keys again in config.toml: {inWords(result.keys_missing)}.</p>}
      {!!result.kept_files?.length && <p>Damaged files were kept beside the restored ones: {inWords(result.kept_files)}.</p>}
    </div>
  );
}

function Card({ children }: { children: React.ReactNode }) {
  return (
    <section className="jarvis-settings-card" aria-label="Backups">
      <div className="jarvis-settings-card-head">
        <h3>Backups</h3>
        <span>Saved on the Jarvis server</span>
      </div>
      {children}
    </section>
  );
}

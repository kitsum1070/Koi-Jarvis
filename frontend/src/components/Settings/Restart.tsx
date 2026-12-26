import { Fragment, useEffect } from 'react';
import { LoaderCircle, RotateCw } from 'lucide-react';
import { toast } from 'sonner';
import { useRestart, type Restart, type RestartState } from '../../lib/restart';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';
import './restart.css';

/** Restarts Jarvis. What happens next is shown by `RestartStatus`. */
export function RestartButton() {
  const { ask, asking, restart } = useRestart();
  return (
    <button type="button" className="jarvis-button flex-none" aria-disabled={asking || !!restart || undefined}
      onClick={() => { if (!restart) void ask(); }}>
      <RotateCw size={14} aria-hidden="true" /> Restart Jarvis
    </button>
  );
}

/**
 * Shows a restart from anywhere in the dashboard. Once Jarvis is back, the page
 * inside starts afresh, so nothing shows what the old server said. What was
 * typed in Chat stays, which a reload of the page would lose.
 */
export function RestartStatus({ children }: { children: React.ReactNode }) {
  const { restart, question, asking, error, hidden, count, go, cancel, hide, resume } = useRestart();

  useEffect(() => { void resume(); }, [resume]);
  useEffect(() => { if (error) toast.error(error); }, [error]);
  // After the children, whose own effects make the place where this appears.
  useEffect(() => { if (count) toast.success('Jarvis restarted.'); }, [count]);

  return (
    <>
      <Fragment key={count}>{children}</Fragment>
      {question && <RestartQuestion state={question} onCancel={() => void cancel()} onGo={(when) => void go(when)} />}
      {restart && !hidden && <RestartView restart={restart} working={asking}
        onCancel={() => void cancel()} onNow={() => void go('now')} onHide={hide} />}
    </>
  );
}

const quietButton = 'px-3 py-2 rounded-lg border border-[var(--color-border)] cursor-pointer';

export function RestartQuestion({ state, onCancel, onGo }: {
  state: RestartState;
  onCancel: () => void;
  onGo: (when: 'idle' | 'now') => void;
}) {
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onCancel(); }}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Jarvis is still working</DialogTitle>
          <DialogDescription>Restarting now cuts this short. Jarvis can also finish it first.</DialogDescription>
        </DialogHeader>
        <ul className="list-disc pl-5">{state.busy.map((item) => <li key={item}>{item}</li>)}</ul>
        <DialogFooter>
          <button type="button" className={quietButton} onClick={onCancel}>Cancel</button>
          <button type="button" className={quietButton} onClick={() => onGo('now')}>Restart now</button>
          <button type="button" autoFocus className="px-3 py-2 rounded-lg cursor-pointer"
            style={{ background: 'var(--color-accent)', color: 'var(--color-bg)' }} onClick={() => onGo('idle')}>Restart when finished</button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** "about 10 seconds", from how long the last start took. */
const expected = (startSeconds: number) => `about ${Math.max(5, Math.ceil((startSeconds + 2) / 5) * 5)} seconds`;

export function RestartView({ restart, working, onCancel, onNow, onHide }: {
  restart: Restart;
  working: boolean;
  onCancel: () => void;
  onNow: () => void;
  onHide: () => void;
}) {
  const { phase, from } = restart;
  if (phase === 'waiting' && from.busy.length) {
    return (
      <div className="jarvis-restart-waiting">
        <p role="status">Jarvis restarts when this is finished: {from.busy.join(' ')}</p>
        <button type="button" className="jarvis-button" aria-disabled={working || undefined} onClick={onCancel}>Cancel</button>
        <button type="button" className="jarvis-button" aria-disabled={working || undefined} onClick={onNow}>Restart now</button>
      </div>
    );
  }
  const late = phase === 'late';
  return (
    <Dialog open onOpenChange={(open) => { if (!open && late) onHide(); }}>
      <DialogContent showCloseButton={false} className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            {!late && <LoaderCircle size={16} aria-hidden="true" className="animate-spin motion-reduce:animate-none" />}
            {late ? 'Jarvis has not come back' : 'Jarvis is restarting'}
          </DialogTitle>
          <DialogDescription>
            {late
              ? 'Open Jarvis from its shortcut on the desktop or in the Start menu. This page carries on by itself as soon as Jarvis answers.'
              : `This usually takes ${expected(from.start_seconds)}. The page carries on by itself.`}
          </DialogDescription>
        </DialogHeader>
        {late && <p>The reason is probably at the end of this file: <code className="[overflow-wrap:anywhere]">{from.log}</code></p>}
        {late && <DialogFooter>
          <button type="button" className={quietButton} onClick={onHide}>Close</button>
        </DialogFooter>}
      </DialogContent>
    </Dialog>
  );
}

import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { useNavigate } from 'react-router';
import { Plus } from 'lucide-react';
import { useDailyReminders } from '../hooks/useDailyData';
import { cancelDailyReminder, createLaterReminder, reminderTime, snoozeTimes, stopRepeatingReminder, type DailyReminder } from '../lib/daily-api';
import { prepareChatDraft } from '../lib/open-chat-draft';
import '../components/Dashboard/dashboard.css';
import './settings-page.css';

const ENDED: Partial<Record<DailyReminder['status'], string>> = { done: 'Sent', missed: 'Missed', cancelled: 'Cancelled' };

/** The button that sets an ended reminder again; cancelled ones have none. */
const AGAIN: Partial<Record<DailyReminder['status'], string>> = { done: 'Remind me again', missed: 'Reschedule' };

function when(item: DailyReminder): string {
  if (item.status === 'sending') return 'Sending now';
  const repeats = item.repeats && ` · ${item.repeats[0].toUpperCase()}${item.repeats.slice(1)}`;
  return reminderTime(item.due_at) + (repeats || '');
}

function localInput(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function RemindersPage() {
  const navigate = useNavigate();
  const { result, refresh } = useDailyReminders();
  const heading = useRef<HTMLHeadingElement>(null);
  const [cancelId, setCancelId] = useState<number | null>(null);
  const [laterItem, setLaterItem] = useState<DailyReminder | null>(null);
  const [laterTime, setLaterTime] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const lastFocus = useRef<Element | null>(null);
  const closed = useRef<number | null>(null);

  // Closing a row's choices puts the keyboard back on the button that opened them.
  const close = (id: number) => {
    closed.current = id;
    setCancelId((open) => (open === id ? null : open));
    setLaterItem((open) => (open?.id === id ? null : open));
  };
  const opener = (id: number) => (button: HTMLButtonElement | null) => {
    if (!button || closed.current !== id) return;
    closed.current = null;
    button.focus();
  };
  const closeOnEscape = (id: number) => (event: KeyboardEvent) => { if (event.key === 'Escape') close(id); };

  // A reminder that goes off takes its buttons with it. If one had the
  // keyboard, the heading takes over instead of the top of the page. Runs on
  // every render, so that a button the user closed is not remembered.
  const shown = useRef(result);
  useEffect(() => {
    if (closed.current !== null) {
      // The row went with its choices, so there is no button to go back to.
      closed.current = null;
      heading.current?.focus({ preventScroll: true });
    }
    const refreshed = shown.current !== result;
    shown.current = result;
    if (!lastFocus.current || lastFocus.current.isConnected) return;
    lastFocus.current = null;
    if (refreshed && document.activeElement === document.body) heading.current?.focus({ preventScroll: true });
  });

  const cancel = async (action: () => Promise<unknown>, done: string) => {
    if (busy) return;
    setBusy(true);
    try { await action(); setNotice(done); }
    catch (error) { setNotice(error instanceof Error ? error.message : 'Could not cancel the reminder.'); }
    finally { setCancelId(null); await refresh(); setBusy(false); heading.current?.focus(); }
  };
  const later = async (id: number, due: number) => {
    if (busy) return;
    if (!Number.isFinite(due) || due <= Date.now() / 1000) { setNotice('Choose a time in the future.'); return; }
    setBusy(true);
    try {
      const created = await createLaterReminder(id, due);
      setNotice(`Reminder set for ${reminderTime(created.due_at)}.`);
      setLaterItem(null);
      heading.current?.focus();
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not set the reminder.'); }
    finally { await refresh(); setBusy(false); }
  };

  // The list is short, so newer reminders can push out the one being set again.
  const recent = result.state === 'ready' ? result.data.recent : [];
  const earlier = laterItem && !recent.some((item) => item.id === laterItem.id) ? [...recent, laterItem] : recent;

  return (
    <div className="dash" onFocus={(event) => { lastFocus.current = event.target; }}>
      <div className="dash-inner reminders">
        <header className="reminders-head">
          <h1 ref={heading} tabIndex={-1}>Reminders</h1>
          <button type="button" className="jarvis-button" onClick={() => { prepareChatDraft('Remind me to '); navigate('/'); }}>
            <Plus size={16} aria-hidden="true" />New reminder
          </button>
        </header>
        <p role="status" className={notice ? 'reminders-notice' : 'sr-only'}>{notice}</p>
        {result.state === 'loading' ? (
          <section className="dash-card" role="status">
            <span className="sr-only">Loading reminders</span>
            {['60%', '45%', '52%'].map((width) => <div key={width} className="dash-skeleton data-skeleton" style={{ width }} />)}
          </section>
        ) : result.state === 'error' ? (
          <section className="dash-card">
            <p className="dash-note">Could not load reminders. <button type="button" className="dash-link" onClick={() => void refresh()}>Try again</button></p>
          </section>
        ) : <>
          {result.stale && (
            <p className="reminders-warning">Could not update the list, so it may be out of date. <button type="button" className="dash-link" onClick={() => void refresh()}>Try again</button></p>
          )}
          {!result.data.delivery_running && (
            <p className="reminders-warning">The reminder service is not running, so reminders may not go off.</p>
          )}
          <section className="dash-card" aria-labelledby="reminders-upcoming">
            <h2 id="reminders-upcoming">Upcoming</h2>
            {result.data.pending.length ? (
              <ul className="dash-list">
                {result.data.pending.map((item) => (
                  <li key={item.id} className="reminders-row">
                    <div><p>{item.text}</p><small>{when(item)}</small></div>
                    {item.status === 'pending' && (cancelId === item.id ? (
                      <div className="reminders-actions" role="group" aria-label={`Cancel ${item.text}`} onKeyDown={closeOnEscape(item.id)}>
                        {item.repeats ? <>
                          <button type="button" className="jarvis-button" aria-disabled={busy}
                            onClick={() => void cancel(() => cancelDailyReminder(item.id), 'Skipped this time. It still repeats.')}>Skip this time</button>
                          <button type="button" className="jarvis-button danger" aria-disabled={busy}
                            onClick={() => void cancel(() => stopRepeatingReminder(item.id), 'Reminder stopped. It will not go off again.')}>Stop repeating</button>
                        </> : (
                          <button type="button" className="jarvis-button danger" aria-disabled={busy}
                            onClick={() => void cancel(() => cancelDailyReminder(item.id), 'Reminder cancelled.')}>Cancel reminder</button>
                        )}
                        <button type="button" className="jarvis-button" autoFocus onClick={() => close(item.id)}>Keep</button>
                      </div>
                    ) : (
                      <button type="button" ref={opener(item.id)} className="jarvis-button" aria-label={`Cancel ${item.text}`} onClick={() => setCancelId(item.id)}>Cancel</button>
                    ))}
                  </li>
                ))}
              </ul>
            ) : <p className="dash-note">Nothing coming up.</p>}
          </section>
          {earlier.length > 0 && (
            <section className="dash-card" aria-labelledby="reminders-earlier">
              <h2 id="reminders-earlier">Earlier</h2>
              <ul className="dash-list">
                {earlier.map((item) => (
                  <li key={item.id} className="reminders-row">
                    <div><p>{item.text}</p><small>{ENDED[item.status]} · {reminderTime(item.due_at)}</small></div>
                    {AGAIN[item.status] && (laterItem?.id === item.id ? (
                      <form className="reminders-later" role="group" aria-label={`${AGAIN[item.status]}: ${item.text}`} onKeyDown={closeOnEscape(item.id)}
                        onSubmit={(event) => { event.preventDefault(); void later(item.id, new Date(laterTime).getTime() / 1000); }}>
                        <div className="reminders-actions">
                          {snoozeTimes().map(({ label }, index) => (
                            <button key={label} type="button" className="jarvis-button" aria-disabled={busy} autoFocus={index === 0}
                              onClick={() => void later(item.id, snoozeTimes()[index].dueAt)}>{label}</button>
                          ))}
                        </div>
                        <div className="reminders-actions">
                          <input type="datetime-local" className="jarvis-field" aria-label="Another time" required
                            value={laterTime} min={localInput(new Date())} onChange={(event) => setLaterTime(event.target.value)} />
                          <button type="submit" className="jarvis-button" aria-disabled={busy}>Set reminder</button>
                          <button type="button" className="jarvis-button" onClick={() => close(item.id)}>Cancel</button>
                        </div>
                      </form>
                    ) : (
                      <button type="button" ref={opener(item.id)} className="jarvis-button" aria-label={`${AGAIN[item.status]}: ${item.text}`}
                        onClick={() => { setLaterItem(item); setLaterTime(localInput(new Date(Date.now() + 3600000))); }}>{AGAIN[item.status]}</button>
                    ))}
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>}
      </div>
    </div>
  );
}

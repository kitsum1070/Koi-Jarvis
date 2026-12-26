import { useEffect, useRef, useState, type ReactNode, type Ref } from 'react';
import { Link, useNavigate } from 'react-router';
import { Bell, CalendarPlus, Check, ListTodo, MessageSquare, Plus, Repeat } from 'lucide-react';
import { useDailyEntries, useDailyReminders } from '../../hooks/useDailyData';
import { dueLabel, reminderTime, setEntryDone, setEntryDue, type DailyEntry } from '../../lib/daily-api';
import { prepareChatDraft } from '../../lib/open-chat-draft';
import { CHATS_NOTE } from '../../lib/chats';
import { useAppStore } from '../../lib/store';
import { useNewChat } from '../../hooks/useNewChat';
import { DueDateForm } from './DueDateForm';
import { formatRelativeTime } from '../Sidebar/ConversationList';

const SHOWN = 4;

function Card({ icon, title, titleRef, count, addLabel, onAdd, children }: {
  icon: ReactNode;
  title: string;
  titleRef?: Ref<HTMLHeadingElement>;
  count?: number;
  addLabel: string;
  onAdd: () => void;
  children: ReactNode;
}) {
  return (
    <section className="dash-card" aria-label={title}>
      <div className="dash-card-head">
        {icon}
        <h2 ref={titleRef} tabIndex={titleRef ? -1 : undefined}>{title}</h2>
        {!!count && <span className="dash-count">{count}</span>}
        <button type="button" className="dash-add" aria-label={addLabel} title={addLabel} onClick={onAdd}><Plus size={17} /></button>
      </div>
      {children}
    </section>
  );
}

function Loading({ what }: { what: string }) {
  return (
    <div role="status">
      <span className="sr-only">Loading {what}</span>
      {['75%', '55%', '65%'].map((width) => <div key={width} className="dash-skeleton data-skeleton" style={{ width }} />)}
    </div>
  );
}

function Unavailable({ what, onRetry }: { what: string; onRetry: () => void }) {
  return (
    <p className="dash-note">
      Could not load {what}. <button type="button" className="dash-link" onClick={onRetry}>Try again</button>
    </p>
  );
}

export function DailyOverview() {
  const navigate = useNavigate();
  const newChat = useNewChat();
  const reminders = useDailyReminders();
  const entries = useDailyEntries();
  const conversations = useAppStore((s) => s.conversations);
  const chatsStatus = useAppStore((s) => s.chatsStatus);
  const [showAll, setShowAll] = useState(false);
  const [lastDone, setLastDone] = useState<DailyEntry | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [datingId, setDatingId] = useState<number | null>(null);
  const undo = useRef<HTMLButtonElement>(null);
  const listsHeading = useRef<HTMLHeadingElement>(null);
  const dated = useRef<number | null>(null);

  // The ticked item leaves the list, so its Undo takes the keyboard.
  useEffect(() => { if (lastDone) undo.current?.focus(); }, [lastDone]);

  // Closing the date form puts the keyboard back on the button that opened it.
  // With its new date, the entry may now be in the part of the list not shown.
  const closeDate = (id: number) => { dated.current = id; setDatingId(null); };
  const dateButton = (id: number) => (button: HTMLButtonElement | null) => {
    if (!button || dated.current !== id) return;
    dated.current = null;
    button.focus();
  };
  useEffect(() => {
    if (dated.current === null) return;
    dated.current = null;
    listsHeading.current?.focus();
  });

  const startChat = (text: string) => {
    prepareChatDraft(text);
    navigate('/');
  };
  const changeEntry = async (entry: DailyEntry, done: boolean) => {
    if (busy) return;
    setBusy(true);
    try {
      await setEntryDone(entry.id, done);
      setNotice(done ? `Done: ${entry.title}` : 'Back on the list.');
      await entries.refresh();
      setLastDone(done ? entry : null);
      setDatingId(null);
      // Undo goes with the notice, so the keyboard goes back to the lists.
      if (!done) listsHeading.current?.focus();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not update the list.');
    } finally {
      setBusy(false);
    }
  };
  const changeDue = async (entry: DailyEntry, dueOn: string | null) => {
    if (busy) return;
    setBusy(true);
    try {
      await setEntryDue(entry.id, dueOn);
      setLastDone(null);
      setNotice(dueOn ? `${dueLabel(dueOn).text}: ${entry.title}` : `No due date: ${entry.title}`);
      await entries.refresh();
      closeDate(entry.id);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not change the due date.');
    } finally {
      setBusy(false);
    }
  };

  const pending = reminders.result.state === 'ready' ? reminders.result.data.pending : [];
  const missed = reminders.result.state === 'ready' ? reminders.result.data.missed ?? 0 : 0;
  const open = entries.result.state === 'ready' ? entries.result.data : [];
  const recent = conversations.filter((chat) => chat.messageCount > 0).slice(0, SHOWN);

  return (
    <div className="dash-cards">
      <Card icon={<Bell size={16} aria-hidden="true" />} title="Reminders" count={pending.length}
        addLabel="New reminder" onAdd={() => startChat('Remind me to ')}>
        {missed > 0 && (
          <p className="dash-note">
            <Link to="/reminders" className="dash-link">{missed === 1 ? '1 reminder was' : `${missed} reminders were`} missed</Link> while Jarvis or the PC was off.
          </p>
        )}
        {reminders.result.state === 'loading' ? <Loading what="reminders" />
          : reminders.result.state === 'error' ? <Unavailable what="reminders" onRetry={() => void reminders.refresh()} />
          : pending.length ? (
            <ul className="dash-list">
              {pending.slice(0, SHOWN).map((r) => (
                <li key={r.id} className="dash-item">
                  <span>{r.text}</span>
                  <small>
                    {r.status === 'sending' ? 'Sending now' : reminderTime(r.due_at)}
                    {r.repeats && <span title={`Repeats ${r.repeats}`}>
                      <Repeat size={12} aria-hidden="true" className="ml-1 inline" /><span className="sr-only">, repeats {r.repeats}</span>
                    </span>}
                  </small>
                </li>
              ))}
            </ul>
          ) : <p className="dash-note">Nothing coming up.</p>}
        {reminders.result.state === 'ready' && reminders.result.stale && <p className="dash-note">Could not update reminders. This list may be out of date.</p>}
        <Link to="/reminders" className="dash-link dash-more">All reminders</Link>
      </Card>

      <Card icon={<ListTodo size={16} aria-hidden="true" />} title="Tasks and lists" titleRef={listsHeading} count={open.length}
        addLabel="Add to a list" onAdd={() => startChat('Add to my to-do list: ')}>
        {entries.result.state === 'loading' ? <Loading what="lists" />
          : entries.result.state === 'error' ? <Unavailable what="lists" onRetry={() => void entries.refresh()} />
          : open.length ? (
            <ul className="dash-list">
              {(showAll ? open : open.slice(0, SHOWN)).map((entry) => {
                const due = entry.due_on ? dueLabel(entry.due_on) : null;
                return (
                  <li key={entry.id}>
                    <div className="dash-item dash-entry">
                      <button type="button" className="dash-check" disabled={busy} aria-label={`Mark ${entry.title} done`} title="Mark done"
                        onClick={() => void changeEntry(entry, true)}><span><Check size={12} strokeWidth={3} aria-hidden="true" /></span></button>
                      <span>{entry.title}</span>
                      {entry.list && <small>{entry.list}</small>}
                      {datingId !== entry.id && (due ? (
                        <button ref={dateButton(entry.id)} type="button" className={due.overdue ? 'dash-due overdue' : 'dash-due'}
                          aria-label={`${due.text}. Change the due date of ${entry.title}`} title="Change due date"
                          onClick={() => setDatingId(entry.id)}>{due.text}</button>
                      ) : (
                        <button ref={dateButton(entry.id)} type="button" className="dash-date-add" aria-label={`Add a due date to ${entry.title}`} title="Add due date"
                          onClick={() => setDatingId(entry.id)}><CalendarPlus size={15} aria-hidden="true" /></button>
                      ))}
                    </div>
                    {datingId === entry.id && (
                      <DueDateForm title={entry.title} dueOn={entry.due_on ?? null} busy={busy}
                        onSave={(dueOn) => void changeDue(entry, dueOn)} onClose={() => closeDate(entry.id)} />
                    )}
                  </li>
                );
              })}
            </ul>
          ) : <p className="dash-note">Nothing to do.</p>}
        {entries.result.state === 'ready' && entries.result.stale && <p className="dash-note">Could not update the lists, so they may be out of date.</p>}
        <p role="status" className={notice ? 'dash-note' : undefined}>
          {notice}{' '}
          {lastDone && <button ref={undo} type="button" disabled={busy} className="dash-link" onClick={() => void changeEntry(lastDone, false)}>Undo</button>}
        </p>
        {open.length > SHOWN && (
          <button type="button" className="dash-link dash-more" aria-expanded={showAll} onClick={() => setShowAll((v) => !v)}>
            {showAll ? 'Show fewer' : `Show all ${open.length}`}
          </button>
        )}
      </Card>

      <Card icon={<MessageSquare size={16} aria-hidden="true" />} title="Recent chats"
        addLabel="New chat" onAdd={newChat}>
        {recent.length ? (
          <ul className="dash-list">
            {recent.map((chat) => (
              <li key={chat.id}>
                <button type="button" className="dash-item" onClick={() => { useAppStore.getState().selectConversation(chat.id); navigate('/'); }}>
                  <span className="truncate">{chat.title}</span>
                  <small><time dateTime={new Date(chat.updatedAt).toISOString()}>{formatRelativeTime(chat.updatedAt)}</time></small>
                </button>
              </li>
            ))}
          </ul>
        ) : <p className="dash-note">{CHATS_NOTE[chatsStatus]}</p>}
      </Card>
    </div>
  );
}

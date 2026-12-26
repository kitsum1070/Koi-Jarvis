import { useCallback, useRef, useState, type MouseEvent, type ReactNode } from 'react';
import { CalendarClock, ChevronDown, CircleCheck, Inbox, ListFilter, Pencil, Search, SlidersHorizontal, Star, Trash2, type LucideIcon } from 'lucide-react';
import { usePopover } from '../../hooks/usePopover';
import { VERDICTS, type IgDigestStatus, type Topic, type Verdict } from '../../lib/igdigest-api';
import { nextCollection, pauseText, statusLine } from '../../lib/igdigest-status';
import { LIST_NAMES, SORTS, filtersOff, sortKind, type Filters, type ListKind, type SortKey } from '../../lib/igdigest-view';

/**
 * A press on plain text inside a panel would hand focus to the page behind it,
 * and a panel closes when focus leaves it. Keep focus where it is instead.
 */
export function keepFocus(event: MouseEvent<HTMLElement>): void {
  const target = (event.target as HTMLElement).closest('input, button, select, a, [tabindex]');
  if (!target || !event.currentTarget.contains(target)) event.preventDefault();
}

const NOUN: Record<ListKind, string> = { new: 'new', watched: 'watched', starred: 'starred', removed: 'removed' };

const LIST_ICONS: Record<ListKind, LucideIcon> = { new: Inbox, watched: CircleCheck, starred: Star, removed: Trash2 };

function Row({ name, icon: Icon, count, what, current, onClick }: { name: string; icon?: LucideIcon; count: number; what: string; current: boolean; onClick: () => void }) {
  return (
    <li>
      <button type="button" aria-current={current ? 'true' : undefined} onClick={onClick}>
        <span className="nm">
          {Icon && <Icon size={16} aria-hidden="true" />}
          {name}
        </span>
        {count > 0 && (
          <span className="n">
            {count}
            <span className="vh"> {what}</span>
          </span>
        )}
      </button>
    </li>
  );
}

/** When the collector last ran and when it runs next, folded away under one line. */
function CollectionStatus({ status }: { status: IgDigestStatus | null }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  usePopover(
    box,
    trigger,
    open,
    useCallback(() => setOpen(false), []),
  );
  if (!status) return null;
  const paused = pauseText(status.schedule);
  // The reason for a pause is a sentence; it goes in the panel, and the button stays one line.
  const short = status.run.running
    ? 'Collecting now'
    : paused
      ? 'Collection paused'
      : nextCollection(status.schedule) || (status.run.pending_now ? `${status.run.pending_now} waiting to be judged` : 'Collection');
  return (
    <div ref={box} className="status">
      <button ref={trigger} type="button" aria-expanded={open} className={paused ? 'warn' : undefined} onClick={() => setOpen((o) => !o)}>
        <CalendarClock size={16} aria-hidden="true" />
        <span className="txt">{short}</span>
        <ChevronDown size={13} className="chev" aria-hidden="true" />
      </button>
      {open && (
        <div className="menu pop" onMouseDown={keepFocus}>
          {paused && <p>{paused}</p>}
          <p>{statusLine(status) || 'Nothing has been collected yet.'}</p>
          {paused && <p>Saved, Following and Reels are paused. A due check can still collect direct messages.</p>}
          {status.schedule && <p>The next check is a plan. Automatic runs need a running scheduler or scheduled task.</p>}
        </div>
      )}
    </div>
  );
}

export interface RailProps {
  list: ListKind;
  topic: string;
  topics: Topic[];
  listCounts: Record<ListKind, number>;
  topicCounts: Record<string, number>;
  status: IgDigestStatus | null;
  onList: (list: ListKind) => void;
  onTopic: (key: string) => void;
  onEditTopics: () => void;
  onCustomise: () => void;
}

/** The lists and the topics, with the page's settings at the foot. */
export function Rail({ list, topic, topics, listCounts, topicCounts, status, onList, onTopic, onEditTopics, onCustomise }: RailProps) {
  const lists: ListKind[] = listCounts.removed ? ['new', 'watched', 'starred', 'removed'] : ['new', 'watched', 'starred'];
  return (
    <aside className="rail">
      <h1>IG Digest</h1>
      <nav className="listnav" aria-label="Lists">
        <ul className="rows">
          {lists.map((l) => (
            <Row key={l} name={LIST_NAMES[l]} icon={LIST_ICONS[l]} count={listCounts[l]} what="Reels" current={list === l} onClick={() => onList(l)} />
          ))}
        </ul>
      </nav>
      <nav className="topicnav" aria-labelledby="igd-topics">
        <h2 className="lab" id="igd-topics">
          Topics
        </h2>
        <ul className="rows topics">
          <Row name="All" count={topicCounts[''] ?? 0} what={NOUN[list]} current={topic === ''} onClick={() => onTopic('')} />
          {topics.map((t) => (
            <Row key={t.key} name={t.name} count={topicCounts[t.key] ?? 0} what={NOUN[list]} current={topic === t.key} onClick={() => onTopic(t.key)} />
          ))}
        </ul>
      </nav>
      <div className="foot">
        <CollectionStatus status={status} />
        <button type="button" aria-label="Edit topics" onClick={onEditTopics}>
          <Pencil size={16} aria-hidden="true" />
          <span className="txt">Edit topics</span>
        </button>
        <button type="button" aria-label="Customise" onClick={onCustomise}>
          <SlidersHorizontal size={16} aria-hidden="true" />
          <span className="txt">Customise</span>
        </button>
      </div>
    </aside>
  );
}

function Menu({ label, button, children }: { label: string; button: (open: boolean) => ReactNode; children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const close = useCallback(() => setOpen(false), []);
  usePopover(box, trigger, open, close);
  return (
    <div ref={box} className="wrap">
      <button ref={trigger} type="button" className="btn" aria-expanded={open} aria-haspopup="true" aria-label={label} onClick={() => setOpen((o) => !o)}>
        {button(open)}
      </button>
      {open && (
        <div
          className="menu pop"
          onMouseDown={keepFocus}
          onKeyDown={(e) => {
            if (e.key !== 'Enter') return;
            e.preventDefault();
            close();
            trigger.current?.focus();
          }}
        >
          {children(() => {
            close();
            trigger.current?.focus();
          })}
        </div>
      )}
    </div>
  );
}

export interface ToolsProps {
  list: ListKind;
  query: string;
  sort: SortKey;
  pin: boolean;
  filters: Filters;
  /** Reels of each rating in this list and topic. */
  counts: Record<Verdict, number>;
  onQuery: (q: string) => void;
  onSort: (sort: SortKey) => void;
  onPin: (pin: boolean) => void;
  onFilters: (filters: Filters) => void;
}

/** Search, order and filters for the grid below. */
export function Tools({ list, query, sort, pin, filters, counts, onQuery, onSort, onPin, onFilters }: ToolsProps) {
  const sorts = SORTS[sortKind(list)];
  const off = filtersOff(filters, list);
  const sortName = sorts.find(([k]) => k === sort)?.[1] ?? sorts[0][1];
  return (
    <div className="tools">
      <label className="search">
        <Search size={16} aria-hidden="true" />
        <span className="vh">Search Reels</span>
        <input
          type="search"
          data-page-search=""
          placeholder="Search"
          autoComplete="off"
          spellCheck={false}
          value={query}
          onChange={(e) => onQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Escape' && query) {
              e.preventDefault();
              onQuery('');
            }
          }}
        />
      </label>
      <Menu
        label={`Sort: ${sortName}`}
        button={() => (
          <>
            <span>{sortName}</span>
            <ChevronDown size={16} aria-hidden="true" />
          </>
        )}
      >
        {(close) => (
          <>
            <fieldset>
              <legend className="vh">Sort</legend>
              {sorts.map(([key, name], i) => (
                <label key={key} className="mi">
                  <input
                    type="radio"
                    name="igd-sort"
                    autoFocus={key === sort || (i === 0 && !sorts.some(([k]) => k === sort))}
                    checked={key === sort}
                    onChange={() => onSort(key)}
                    // A click picks and closes; the arrow keys only pick.
                    onClick={(e) => e.detail > 0 && close()}
                  />
                  <span>{name}</span>
                </label>
              ))}
            </fieldset>
            {list === 'watched' && (
              <>
                <div className="gap" />
                <label className="mi">
                  <input type="checkbox" checked={pin} onChange={(e) => onPin(e.target.checked)} />
                  <span>Starred at the top</span>
                </label>
              </>
            )}
          </>
        )}
      </Menu>
      <Menu
        label={off ? `Filter, ${off} in use` : 'Filter'}
        button={() => (
          <>
            <ListFilter size={16} aria-hidden="true" />
            <span>Filter</span>
            {off > 0 && <span className="n">{off}</span>}
          </>
        )}
      >
        {() => (
          <>
            <fieldset>
              <legend>Ratings to show</legend>
              {VERDICTS.map((v, i) => (
                <label key={v} className="mi">
                  <input
                    type="checkbox"
                    autoFocus={i === 0}
                    checked={filters.verdicts[v]}
                    onChange={(e) => onFilters({ ...filters, verdicts: { ...filters.verdicts, [v]: e.target.checked } })}
                  />
                  <span>{v}</span>
                  <span className="n">
                    {counts[v]}
                    <span className="vh"> Reels</span>
                  </span>
                </label>
              ))}
            </fieldset>
            {list !== 'starred' && (
              <>
                <div className="gap" />
                <label className="mi">
                  <input type="checkbox" checked={filters.starredOnly} onChange={(e) => onFilters({ ...filters, starredOnly: e.target.checked })} />
                  <span>Starred only</span>
                </label>
              </>
            )}
            {off > 0 && (
              <button
                type="button"
                className="link reset"
                onClick={(e) => {
                  // This button goes away with the filters, so the keyboard moves to the first rating.
                  e.currentTarget.closest('.menu')?.querySelector('input')?.focus();
                  onFilters({ verdicts: { Gold: true, Silver: true, Bronze: true }, starredOnly: false });
                }}
              >
                Show everything
              </button>
            )}
          </>
        )}
      </Menu>
    </div>
  );
}

/** An empty list, a failed load, or nothing found: what happened and what to do next. */
export function Notice({ title, children, action }: { title: string; children?: ReactNode; action?: { label: string; onClick: () => void } }) {
  return (
    <div className="empty">
      <h3>{title}</h3>
      {children && <p>{children}</p>}
      {action && (
        <button type="button" className="btn" onClick={action.onClick}>
          {action.label}
        </button>
      )}
    </div>
  );
}

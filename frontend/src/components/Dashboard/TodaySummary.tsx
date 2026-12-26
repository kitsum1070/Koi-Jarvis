import { useSyncExternalStore, type ReactNode } from 'react';
import { Link } from 'react-router';
import { Settings2, Sun } from 'lucide-react';
import { dueLines, eventLines, isOutdated, summaryFeed, summaryWasOn, type SummaryFacts, type SummaryLine } from '../../lib/today-summary';
import './today-summary.css';

const EVENTS_SHOWN = 6;
/** In Chat, where the examples and links share the screen. */
const EVENTS_SHOWN_IN_CHAT = 4;
const DUE_SHOWN = 3;
const SETTINGS = '/settings?section=features';

/** Today's events, what is due and the weather. Shows nothing unless it is switched on. */
export function TodaySummary({ listsAreNear = false, className = '' }: {
  /** The lists are on the same page, so what is due is not repeated. */
  listsAreNear?: boolean;
  className?: string;
}) {
  const result = useSyncExternalStore(summaryFeed.subscribe, summaryFeed.get, summaryFeed.get);
  if (result.state === 'error' || (result.state === 'ready' && (!result.data.enabled || isOutdated(result.data)))) return null;
  if (result.state === 'loading' && !summaryWasOn()) return null;
  return (
    <section className={`today ${className}`} aria-label="Today">
      <div className="today-head">
        <Sun size={16} aria-hidden="true" />
        <h2>Today</h2>
        <Link to={SETTINGS} aria-label="Morning summary settings" title="Morning summary settings"><Settings2 size={15} aria-hidden="true" /></Link>
      </div>
      {result.state === 'ready' && result.data.enabled
        ? <SummaryContent facts={result.data} withDue={!listsAreNear} />
        : <div role="status">
            <span className="sr-only">Loading today</span>
            {['60%', '45%'].map((width) => <div key={width} className="today-skeleton data-skeleton" style={{ width }} />)}
          </div>}
    </section>
  );
}

export function SummaryContent({ facts, withDue, now = new Date() }: { facts: SummaryFacts; withDue: boolean; now?: Date }) {
  const { events, due, weather } = facts;
  const eventRows = eventLines(events.items, now);
  const dueRows = withDue ? dueLines(due.items, facts.day) : [];
  const moreDue = dueRows.length - DUE_SHOWN;
  const eventsShown = withDue ? EVENTS_SHOWN_IN_CHAT : EVENTS_SHOWN;
  const moreEvents = eventRows.length - eventsShown;
  const isEmpty = !eventRows.length && !dueRows.length;

  const notes: ReactNode[] = [];
  if (events.state === 'failed') {
    notes.push(<>Google Calendar could not be read. <Link to="/data-sources">Check the connection</Link></>);
  } else if (events.missing.length) {
    notes.push(`Could not read ${events.missing.join(', ')} in Google Calendar.`);
  } else if (events.state === 'ok' && !eventRows.length) {
    const left = events.items.length + events.earlier > 0 ? 'Nothing more' : 'Nothing';
    notes.push(`${left} in your calendar today${withDue && isEmpty && due.state === 'ok' ? ', and nothing due' : ''}.`);
  }
  if (withDue && due.state === 'failed') notes.push('Your lists could not be read.');
  if (weather.state === 'failed') notes.push('The weather could not be fetched.');
  if (weather.state === 'unknown_place') {
    notes.push(<>No forecast was found for {weather.place}. <Link to={SETTINGS}>Change the town</Link></>);
  }
  if (events.state === 'off' && weather.state === 'no_place' && !dueRows.length) {
    notes.push(<>{withDue && due.state === 'ok' && 'Nothing due today. '}To see events and the weather here, <Link to={SETTINGS}>connect your calendar or add your town</Link>.</>);
  }

  return (
    <>
      <ul className="today-lines">
        {eventRows.slice(0, eventsShown).map((row) => <Row key={row.key} row={row} />)}
        {moreEvents > 0 && <li><span /><span className="today-note">and {moreEvents} more in your calendar</span></li>}
        {dueRows.slice(0, DUE_SHOWN).map((row) => <Row key={row.key} row={row} />)}
        {moreDue > 0 && <li><span /><Link to="/dashboard">{moreDue} more due</Link></li>}
        {weather.state === 'ok' && <Row row={{ key: 'weather', label: weather.place, text: weather.text }} />}
      </ul>
      {notes.map((note, i) => <p key={i} className="today-note">{note}</p>)}
    </>
  );
}

function Row({ row }: { row: SummaryLine }) {
  return (
    <li>
      <span className={row.label === 'Overdue' ? 'today-label overdue' : 'today-label'}>{row.label}</span>
      <span className="today-text">{row.text}{row.note && <span className="today-place">{row.note}</span>}</span>
    </li>
  );
}

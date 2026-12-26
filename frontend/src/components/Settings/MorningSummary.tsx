import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Link } from 'react-router';
import { fetchSummarySettings, saveSummarySettings, summaryFeed, type SummarySettings } from '../../lib/today-summary';
import { SettingRowContext, Switch } from './Switch';

const message = (error: unknown) => error instanceof Error ? error.message : String(error);
type Change = Parameters<typeof saveSummarySettings>[0];

/** Switches the morning summary on, with what it needs. Saved on the server. */
export function MorningSummarySettings() {
  const [settings, setSettings] = useState<SummarySettings | null>(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState<Change | null>(null);
  const mounted = useRef(true);

  const run = async (request: Promise<SummarySettings>) => {
    setError('');
    try {
      const next = await request;
      if (mounted.current) setSettings(next);
    } catch (e) {
      if (mounted.current) setError(message(e));
    } finally {
      if (mounted.current) setSaving(null);
    }
  };
  useEffect(() => {
    mounted.current = true;
    void run(fetchSummarySettings());
    return () => { mounted.current = false; };
  }, []);

  return <MorningSummaryView settings={settings} error={error} saving={saving}
    onRetry={() => void run(fetchSummarySettings())}
    onChange={(change) => {
      // One at a time, so that each answer shows the latest settings.
      if (saving) return;
      setSaving(change);
      void run(saveSummarySettings(change)).then(() => summaryFeed.refresh());
    }} />;
}

export function MorningSummaryView({ settings, error, saving, onRetry, onChange }: {
  settings: SummarySettings | null;
  error: string;
  /** The change being saved, shown as made meanwhile. */
  saving: Change | null;
  onRetry: () => void;
  onChange: (change: Change) => void;
}) {
  const townId = useId();
  const [town, setTown] = useState<string | null>(null);
  const shown = settings && { ...settings, ...saving };
  const typed = town ?? shown?.place ?? '';
  const saveTown = (event: FormEvent) => {
    event.preventDefault();
    if (typed.trim() !== settings?.place) onChange({ place: typed.trim() });
  };

  return (
    <section className="jarvis-settings-card" aria-label="Morning summary">
      <div className="jarvis-settings-card-head">
        <h3>Morning summary</h3>
        <span>Saved on the Jarvis server</span>
      </div>
      {!shown && !error && <p role="status" className="text-sm">Loading...</p>}
      {error && <div className="flex flex-wrap items-center justify-between gap-3 py-2 text-sm">
        <p role="alert" className="text-[var(--color-error)]">{error}</p>
        {!settings && <button type="button" className="jarvis-button" onClick={onRetry}>Try again</button>}
      </div>}
      {shown && <Row label="Show the morning summary"
        description="Today's events, what is due and the weather, on Chat's first screen and the Dashboard. While this is off, nothing is looked up for it.">
        <Switch label="Show the morning summary" checked={shown.enabled} onToggle={() => onChange({ enabled: !shown.enabled })} />
      </Row>}
      {shown?.enabled && <>
        <Row label="Koi shows it too" description="Once a day, the first time she is open between 6:00 and 15:00. She stays quiet if there is nothing to say.">
          <Switch label="Koi shows it too" checked={shown.in_koi} onToggle={() => onChange({ in_koi: !shown.in_koi })} />
        </Row>
        <Row label="Events" description="From your Google Calendar.">
          {shown.calendar_connected
            ? <span className="jarvis-value">Connected</span>
            : <Link to="/data-sources" className="jarvis-button">Connect</Link>}
        </Row>
        <Row label="Town for the weather" htmlFor={townId}
          description="Leave empty for no weather. Only the town is sent to Open-Meteo for the forecast. Jarvis also uses it when you ask about the weather without naming a place."
          status={<div role="status">{shown.found && !saving && <span className="text-xs text-[var(--color-success)]">Saved. Showing {shown.found}.</span>}</div>}>
          <form className="flex flex-wrap items-center gap-2" onSubmit={saveTown}>
            <input id={townId} type="text" className="jarvis-field w-44" value={typed} maxLength={120} placeholder="Town, country"
              aria-describedby={`${townId}-about`} onChange={(event) => setTown(event.target.value)} />
            <button type="submit" className="jarvis-button" disabled={!!saving || typed.trim() === settings?.place}>Save</button>
          </form>
        </Row>
      </>}
    </section>
  );
}

function Row({ label, description, htmlFor, status, children }: {
  label: string; description: string; htmlFor?: string; status?: ReactNode; children: ReactNode;
}) {
  const ownId = useId();
  const descriptionId = htmlFor ? `${htmlFor}-about` : ownId;
  return (
    <div className="jarvis-settings-row">
      <div className="min-w-0">
        {htmlFor ? <label htmlFor={htmlFor} className="block">{label}</label> : <div>{label}</div>}
        <div id={descriptionId} className="text-[var(--color-text-secondary)]">{description}</div>
        {status}
      </div>
      <div className="jarvis-settings-control">
        <SettingRowContext.Provider value={{ descriptionId }}>{children}</SettingRowContext.Provider>
      </div>
    </div>
  );
}

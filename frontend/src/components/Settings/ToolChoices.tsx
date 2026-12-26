import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { RotateCw } from 'lucide-react';
import { fetchToolSelection, switchTool, toolGroups, type ToolSelection } from '../../lib/tool-choices';
import { RestartButton } from './Restart';
import { SettingRowContext, Switch } from './Switch';

const message = (error: unknown) => error instanceof Error ? error.message : String(error);

/** The tools Jarvis may use, loaded from the server and saved there. */
export function ToolChoices() {
  const [selection, setSelection] = useState<ToolSelection | null>(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState('');
  const mounted = useRef(true);
  const busy = useRef(false);

  const run = useCallback(async (request: Promise<ToolSelection>) => {
    busy.current = true;
    setError('');
    try {
      const next = await request;
      if (mounted.current) setSelection(next);
    } catch (e) {
      if (mounted.current) setError(message(e));
    } finally {
      busy.current = false;
      if (mounted.current) setSaving('');
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    void run(fetchToolSelection());
    return () => { mounted.current = false; };
  }, [run]);

  return <ToolChoicesView
    selection={selection}
    error={error}
    saving={saving}
    onRetry={() => { if (!busy.current) void run(fetchToolSelection()); }}
    onSwitch={(name, on) => {
      // One change at a time, so that each answer shows the latest list.
      if (busy.current) return;
      setSaving(name);
      void run(switchTool(name, on));
    }}
  />;
}

export function ToolChoicesView({ selection, error, saving, onRetry, onSwitch }: {
  selection: ToolSelection | null;
  error: string;
  /** The tool being saved, shown in its new state meanwhile. */
  saving: string;
  onRetry: () => void;
  onSwitch: (name: string, on: boolean) => void;
}) {
  const id = useId();
  if (!selection) {
    return (
      <div className="jarvis-settings-card text-sm">
        {error
          ? <div className="flex flex-wrap items-center justify-between gap-3">
              <p role="alert">{error}</p>
              <button type="button" className="jarvis-button" onClick={onRetry}>Try again</button>
            </div>
          : <p role="status">Loading tools...</p>}
      </div>
    );
  }
  return (
    <>
      <div className="jarvis-tools-note">
        <p>
          {selection.agent_uses_tools
            ? 'These apply to Chat, Koi and Voice Clip. Each agent on the Agents page has its own tools.'
            : 'Jarvis is running without an agent that can use tools, so these have no effect at the moment.'}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <div role="status">
            {selection.restart_needed && <p className="jarvis-tools-restart">
              <RotateCw size={15} aria-hidden="true" /> Restart Jarvis to apply your changes.
            </p>}
          </div>
          {selection.restart_needed && <RestartButton />}
        </div>
        {error && <p role="alert" className="text-[var(--color-error)]">{error}</p>}
      </div>
      {toolGroups(selection.tools).map(([group, tools]) => (
        <section key={group} className="jarvis-settings-card" aria-label={group}>
          <div className="jarvis-settings-card-head"><h3>{group}</h3></div>
          {tools.map((tool) => {
            const descriptionId = `${id}-${tool.name}`;
            const on = saving === tool.name ? !tool.enabled : tool.enabled;
            return (
              <div key={tool.name} className="jarvis-settings-row">
                <div className="min-w-0">
                  <div>{tool.label}</div>
                  <div id={descriptionId}>
                    <div className="text-[var(--color-text-secondary)]">{tool.description}</div>
                    {on !== tool.running && <div className="jarvis-tools-state">{on ? 'On after a restart' : 'Off after a restart'}</div>}
                    {on && tool.needs_key && <div className="jarvis-tools-state">Needs a key before it works</div>}
                  </div>
                </div>
                <div className="jarvis-settings-control">
                  <SettingRowContext.Provider value={{ descriptionId }}>
                    <Switch label={tool.label} checked={on} onToggle={() => onSwitch(tool.name, !tool.enabled)} />
                  </SettingRowContext.Provider>
                </div>
              </div>
            );
          })}
        </section>
      ))}
      {selection.fixed.length > 0 && <section className="jarvis-settings-card" aria-label="Only in config.toml">
        <div className="jarvis-settings-card-head"><h3>Only in config.toml</h3></div>
        <p className="text-[0.8125rem] text-[var(--color-text-secondary)]">
          Tools that run code, change files or act for you are not switched on this page. To change one, edit the enabled list under [tools] in config.toml, then restart Jarvis.
        </p>
        {selection.fixed.map((tool) => (
          <div key={tool.name} className="jarvis-settings-row">
            <div className="min-w-0">
              <div>{tool.label}</div>
              <div className="text-[var(--color-text-secondary)]">{tool.reason}{tool.label !== tool.name && <> (<code>{tool.name}</code>)</>}</div>
            </div>
            <div className={tool.enabled ? 'jarvis-tools-on' : 'jarvis-tools-off'}>{tool.enabled ? 'On' : 'Off'}</div>
          </div>
        ))}
      </section>}
    </>
  );
}

import { useEffect, useState } from 'react';
import { updateManagedAgent, type ManagedAgent } from '../../lib/api';
import { draftProblem, lockedTools, settingsChanges, settingsDraft, type AgentSettingsDraft } from '../../lib/agent-settings';
import { fetchToolSelection, type ToolSelection } from '../../lib/tool-choices';
import { ScheduleFields } from './ScheduleFields';
import { ToolChecklist } from './ToolChecklist';

const message = (error: unknown) => error instanceof Error ? error.message : String(error);
const field = { background: 'var(--color-bg)', border: '1px solid var(--color-border)', color: 'var(--color-text)' };

/** Edits the schedule, budget and tools of a saved agent. */
export function AgentSettingsEditor({ agent, onClose, onSaved }: {
  agent: ManagedAgent;
  onClose: () => void;
  onSaved: () => void;
}) {
  // The page reloads the agent while the form is open; compare with what the form started from.
  const [startConfig] = useState(agent.config);
  const [original] = useState(() => settingsDraft(startConfig));
  const [draft, setDraft] = useState(original);
  const [selection, setSelection] = useState<ToolSelection | null>(null);
  const [toolsError, setToolsError] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let cancelled = false;
    fetchToolSelection()
      .then((next) => { if (!cancelled) setSelection(next); })
      .catch((e) => { if (!cancelled) setToolsError(message(e)); });
    return () => { cancelled = true; };
  }, []);

  async function save() {
    setSaving(true);
    setError('');
    try {
      await updateManagedAgent(agent.id, settingsChanges(startConfig, draft));
      onSaved();
    } catch (e) {
      setError(message(e));
      setSaving(false);
    }
  }

  return <AgentSettingsForm
    draft={draft}
    savedTools={original.tools}
    spent={agent.total_cost ?? 0}
    selection={selection}
    toolsError={toolsError}
    error={error}
    saving={saving}
    onChange={(change) => setDraft((current) => ({ ...current, ...change }))}
    onSave={save}
    onClose={onClose}
  />;
}

export function AgentSettingsForm({ draft, savedTools, spent, selection, toolsError, error, saving, onChange, onSave, onClose }: {
  draft: AgentSettingsDraft;
  /** The agent's tools before this edit. */
  savedTools: string[];
  /** Dollars used since the agent was created. */
  spent: number;
  selection: ToolSelection | null;
  toolsError: string;
  error: string;
  saving: boolean;
  onChange: (change: Partial<AgentSettingsDraft>) => void;
  onSave: () => void;
  onClose: () => void;
}) {
  const problem = draftProblem(draft);
  const locked = selection ? lockedTools(savedTools, selection.tools, selection.fixed) : [];
  return (
    <form
      className="space-y-4"
      onSubmit={(e) => { e.preventDefault(); if (!problem && !saving) onSave(); }}
    >
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div>
          <label htmlFor="edit-agent-schedule" className="block text-sm font-medium mb-1 text-[var(--color-text-secondary)]">Schedule</label>
          <ScheduleFields
            id="edit-agent-schedule"
            type={draft.scheduleType}
            value={draft.scheduleValue}
            onChange={(scheduleType, scheduleValue) => onChange({ scheduleType, scheduleValue })}
          />
        </div>
        <div>
          <label htmlFor="edit-agent-budget" className="block text-sm font-medium mb-1 text-[var(--color-text-secondary)]">Budget ($)</label>
          <input
            id="edit-agent-budget"
            type="number"
            step="any"
            min="0"
            value={draft.budget}
            onChange={(e) => onChange({ budget: e.target.value })}
            placeholder="No limit"
            aria-describedby="edit-agent-budget-note"
            className="w-full px-3 py-2 rounded-lg text-sm"
            style={field}
          />
          <p id="edit-agent-budget-note" className="text-xs mt-1 text-[var(--color-text-secondary)]">
            The agent stops once its runs, chats and messages cost more than this. Costs are worked out from list prices. Models on this computer, and paid ones without a known price, count as free. Used so far: ${spent.toFixed(2)}.
          </p>
        </div>
      </div>

      <ToolChecklist
        selection={selection}
        error={toolsError}
        locked={locked}
        chosen={draft.tools}
        onChange={(tools) => onChange({ tools })}
      />

      {(problem || error) && <p role="alert" className="text-sm text-[var(--color-error)]">{problem || error}</p>}
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={saving || !!problem}
          className="text-xs px-3 py-1.5 rounded font-medium cursor-pointer disabled:opacity-50 disabled:cursor-default"
          style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)' }}
        >
          {saving ? 'Saving...' : 'Save'}
        </button>
        <button
          type="button"
          onClick={onClose}
          className="text-xs px-3 py-1.5 rounded cursor-pointer"
          style={{ color: 'var(--color-text-secondary)', border: '1px solid var(--color-border)' }}
        >
          Cancel
        </button>
      </div>
    </form>
  );
}

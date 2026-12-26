import { useId } from 'react';
import { toolGroups, type FixedTool, type ToolSelection } from '../../lib/tool-choices';

/** The tools an agent may use, by group. `locked` ones can be switched off but not on again. */
export function ToolChecklist({ selection, error, locked = [], chosen, note, onChange }: {
  selection: ToolSelection | null;
  error: string;
  locked?: FixedTool[];
  chosen: string[];
  note?: string;
  onChange: (tools: string[]) => void;
}) {
  const id = useId();
  const row = (name: string, label: string, description: string) => (
    <label key={name} className="flex items-start gap-2 text-sm cursor-pointer">
      <input
        type="checkbox"
        className="mt-1"
        aria-labelledby={`${id}-${name}`}
        aria-describedby={`${id}-${name}-about`}
        checked={chosen.includes(name)}
        onChange={(e) => onChange(e.target.checked ? [...chosen, name] : chosen.filter((tool) => tool !== name))}
      />
      <span>
        <span id={`${id}-${name}`}>{label}</span>
        <span id={`${id}-${name}-about`} className="block text-xs text-[var(--color-text-secondary)]">{description}</span>
      </span>
    </label>
  );

  return (
    <fieldset>
      <legend className="text-sm font-medium mb-1 text-[var(--color-text-secondary)]">Tools</legend>
      {note && <p className="text-xs mb-2 text-[var(--color-text-secondary)]">{note}</p>}
      {!selection && (error
        ? <p role="alert" className="text-sm">{error}</p>
        : <p role="status" className="text-sm">Loading tools...</p>)}
      {selection && (
        <div
          className="max-h-80 overflow-y-auto rounded-lg p-3 space-y-4"
          style={{ background: 'var(--color-bg)', border: '1px solid var(--color-border)', color: 'var(--color-text)' }}
        >
          {locked.length > 0 && (
            <section aria-label="Can only be switched off here">
              <h3 className="text-xs font-semibold mb-2">Can only be switched off here</h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                {locked.map((tool) => row(tool.name, tool.label, tool.reason))}
              </div>
            </section>
          )}
          {toolGroups(selection.tools).map(([group, tools]) => (
            <section key={group} aria-label={group}>
              <h3 className="text-xs font-semibold mb-2">{group}</h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                {tools.map((tool) => row(
                  tool.name,
                  tool.label,
                  tool.needs_key ? `${tool.description} Needs a key before it works.` : tool.description,
                ))}
              </div>
            </section>
          ))}
        </div>
      )}
    </fieldset>
  );
}

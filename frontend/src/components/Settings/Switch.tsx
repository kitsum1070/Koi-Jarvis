import { createContext, useContext } from 'react';

/**
 * Ids of the row's label and description, for the control inside it. A text
 * field that takes `controlId` calls `claimLabel` so the label points at it.
 */
export const SettingRowContext = createContext<{
  labelId?: string;
  descriptionId?: string;
  controlId?: string;
  claimLabel?: () => void;
} | null>(null);

/** An on/off switch named by the row it sits in, or by `label`. */
export function Switch({
  checked,
  onToggle,
  disabled = false,
  label,
}: {
  checked: boolean;
  onToggle: () => void;
  disabled?: boolean;
  label?: string;
}) {
  const row = useContext(SettingRowContext);
  const on = checked && !disabled;
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      aria-labelledby={label ? undefined : row?.labelId}
      aria-describedby={row?.descriptionId}
      disabled={disabled}
      onClick={onToggle}
      className="relative w-11 h-6 rounded-full transition-colors cursor-pointer disabled:cursor-default disabled:opacity-40"
      style={{ background: on ? 'var(--color-accent)' : 'var(--color-bg-tertiary)' }}
    >
      <span
        className="absolute top-0.5 left-0.5 w-5 h-5 rounded-full transition-transform bg-white"
        style={{
          transform: on ? 'translateX(20px)' : 'translateX(0)',
          boxShadow: '0 1px 3px rgba(0,0,0,0.2)',
        }}
      />
    </button>
  );
}

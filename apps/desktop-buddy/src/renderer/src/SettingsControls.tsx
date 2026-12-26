import { useId, type ReactNode } from 'react';

export interface Option<T extends string | number> {
  value: T;
  label: string;
  /** A colour shown as a dot before the label. */
  dot?: string;
}

/** A row of choices that reads as one control: radio buttons, so arrow keys move between them. */
export function Choice<T extends string | number>({
  legend,
  options,
  value,
  onChange,
}: {
  legend: string;
  options: readonly Option<T>[];
  value: T;
  onChange: (value: T) => void;
}) {
  const name = useId();
  return (
    <fieldset className="ls-field">
      <legend>{legend}</legend>
      <div className="ls-seg">
        {options.map((o) => (
          <label key={o.value}>
            <input
              type="radio"
              name={name}
              checked={value === o.value}
              onChange={() => onChange(o.value)}
            />
            <span>
              {o.dot && <i className="ls-dot" style={{ background: o.dot }} aria-hidden="true" />}
              {o.label}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export function Check({
  checked,
  onChange,
  children,
  hint,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  children: ReactNode;
  hint?: ReactNode;
}) {
  const hintId = useId();
  return (
    <div className="ls-check">
      <label>
        <input
          type="checkbox"
          checked={checked}
          onChange={(e) => onChange(e.target.checked)}
          aria-describedby={hint ? hintId : undefined}
        />
        <span>{children}</span>
      </label>
      {hint && (
        <p id={hintId} className="ls-hint">
          {hint}
        </p>
      )}
    </div>
  );
}

/** A slider with its value beside the label and, when `onReset` is given, a way back. */
export function Slider({
  id: givenId,
  label,
  value,
  text = `${value}%`,
  range,
  step,
  onChange,
  onReset,
  ends,
}: {
  id?: string;
  label: string;
  value: number;
  text?: string;
  range: readonly [number, number];
  step: number;
  onChange: (value: number) => void;
  onReset?: (() => void) | undefined;
  ends?: readonly [string, string];
}) {
  const ownId = useId();
  const id = givenId ?? ownId;
  return (
    <div className="ls-slider">
      <div className="ls-slider-head">
        <label htmlFor={id}>{label}</label>
        <output htmlFor={id}>{text}</output>
        {onReset && (
          <button
            type="button"
            className="ls-link"
            aria-label={`Reset ${label.toLowerCase()}`}
            onClick={(e) => {
              // The button goes once there is nothing to reset; the slider takes the keyboard.
              e.currentTarget.closest('.ls-slider')?.querySelector('input')?.focus();
              onReset();
            }}
          >
            Reset
          </button>
        )}
      </div>
      <input
        id={id}
        type="range"
        min={range[0]}
        max={range[1]}
        step={step}
        value={value}
        aria-valuetext={text}
        onChange={(e) => onChange(Number(e.target.value))}
      />
      {ends && (
        <div className="ls-ends" aria-hidden="true">
          <span>{ends[0]}</span>
          <span>{ends[1]}</span>
        </div>
      )}
    </div>
  );
}

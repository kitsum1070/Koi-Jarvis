import { useState } from 'react';

/** Sets, changes or removes the due date of one list entry. */
export function DueDateForm({ title, dueOn, busy, onSave, onClose }: {
  title: string;
  dueOn: string | null;
  busy: boolean;
  onSave: (dueOn: string | null) => void;
  onClose: () => void;
}) {
  const [value, setValue] = useState(dueOn ?? '');
  return (
    <form className="dash-due-form" aria-label={`Due date of ${title}`}
      onKeyDown={(event) => { if (event.key === 'Escape') onClose(); }}
      onSubmit={(event) => { event.preventDefault(); onSave(value); }}>
      <input type="date" className="jarvis-field" aria-label="Due date" required autoFocus min="2000-01-01" max="2099-12-31"
        value={value} onChange={(event) => setValue(event.target.value)} />
      <button type="submit" className="jarvis-button" aria-disabled={busy}>Save</button>
      {dueOn && <button type="button" className="jarvis-button" aria-disabled={busy} onClick={() => onSave(null)}>Remove date</button>}
      <button type="button" className="jarvis-button" onClick={onClose}>Cancel</button>
    </form>
  );
}

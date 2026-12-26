import { useEffect, useRef } from 'react';

/**
 * Keeps the keyboard's place when a form takes the place of its Edit button:
 * focus goes to the form's first field, and back to the button afterwards.
 */
export function useEditFocus<Form extends HTMLElement = HTMLDivElement>(editing: boolean) {
  const button = useRef<HTMLButtonElement>(null);
  const form = useRef<Form>(null);
  const wasEditing = useRef(false);

  useEffect(() => {
    if (editing) form.current?.querySelector<HTMLElement>('input, select, textarea')?.focus();
    // Someone who has already moved on to another control stays there.
    else if (wasEditing.current && document.activeElement === document.body) button.current?.focus();
    wasEditing.current = editing;
  }, [editing]);

  return { button, form };
}

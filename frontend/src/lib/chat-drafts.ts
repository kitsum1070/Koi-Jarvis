import { useCallback, useSyncExternalStore } from 'react';

/**
 * Unsent text in the chat message box, one draft per conversation. It lives
 * outside the component, so leaving the chat page (Escape and a page shortcut,
 * a sidebar link) and coming back keeps what was typed. Drafts last until the
 * page is reloaded.
 */
const drafts = new Map<string, string>();
const listeners = new Set<() => void>();

/** The draft key for a conversation; a chat that has not started yet uses ''. */
export function draftKey(conversationId: string | null): string {
  return conversationId ?? '';
}

export function readDraft(key: string): string {
  return drafts.get(key) ?? '';
}

export function writeDraft(key: string, text: string): void {
  if (readDraft(key) === text) return;
  if (text) drafts.set(key, text);
  else drafts.delete(key);
  for (const listener of listeners) listener();
}

/** The draft waiting to be sent as soon as the chat page shows it. */
let sendWhenShown: string | null = null;

export function sendDraftWhenShown(key: string): void {
  sendWhenShown = key;
}

/** Whether the draft for `key` should go now; true once per request. */
export function takeSendRequest(key: string): boolean {
  if (sendWhenShown !== key) return false;
  sendWhenShown = null;
  return true;
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export type DraftUpdate = string | ((previous: string) => string);

/** The draft for `key` and a setter that writes to the same conversation. */
export function useDraft(key: string): [string, (next: DraftUpdate) => void] {
  const read = useCallback(() => readDraft(key), [key]);
  const text = useSyncExternalStore(subscribe, read, read);
  const update = useCallback(
    (next: DraftUpdate) => writeDraft(key, typeof next === 'function' ? next(readDraft(key)) : next),
    [key],
  );
  return [text, update];
}

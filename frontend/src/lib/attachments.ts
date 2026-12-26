import { useCallback, useSyncExternalStore } from 'react';

/**
 * What is sent along with chat messages and kept only while the page is open:
 * pictures and files. A saved message holds no more than their number or names.
 */
export function attachmentStore<T>(max: number) {
  const drafts = new Map<string, readonly T[]>();
  const sent = new Map<string, readonly T[]>();
  const listeners = new Set<() => void>();
  const none: readonly T[] = [];

  function changed(): void {
    for (const listener of listeners) listener();
  }

  /** The unsent ones, by the same key as the unsent text (see chat-drafts). */
  function readDraft(key: string): readonly T[] {
    return drafts.get(key) ?? none;
  }

  function writeDraft(key: string, items: readonly T[]): void {
    if (items.length) drafts.set(key, items);
    else drafts.delete(key);
    changed();
  }

  function moveDraft(from: string, to: string): void {
    const items = readDraft(from);
    if (from === to || !items.length) return;
    drafts.set(to, items);
    drafts.delete(from);
    changed();
  }

  function useDraft(key: string): readonly T[] {
    const subscribe = useCallback((listener: () => void) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    }, []);
    const read = useCallback(() => readDraft(key), [key]);
    return useSyncExternalStore(subscribe, read, read);
  }

  /** Those sent with a message, while the page they were sent from is open. */
  function sentWith(messageId: string): readonly T[] {
    return sent.get(messageId) ?? none;
  }

  function keepSent(messageId: string, items: readonly T[]): void {
    if (items.length) sent.set(messageId, items);
    else sent.delete(messageId);
  }

  /** Forgets those of a deleted chat, sent and unsent. */
  function forget(chatId: string, messageIds: readonly string[]): void {
    for (const id of messageIds) sent.delete(id);
    drafts.delete(chatId);
    changed();
  }

  /**
   * Those a request takes along, by message: the last message's, then, if
   * `earlier` ones may go too, the latest before it while they fit. A message's
   * own go together or not at all.
   */
  function forRequest(messageIds: readonly string[], earlier: boolean): Map<string, readonly T[]> {
    const chosen = new Map<string, readonly T[]>();
    let room = max;
    for (const id of messageIds.slice(earlier ? 0 : -1).reverse()) {
      const items = sentWith(id);
      if (items.length > room) break;
      if (items.length) chosen.set(id, items);
      room -= items.length;
    }
    return chosen;
  }

  return { readDraft, writeDraft, moveDraft, useDraft, sentWith, keepSent, forget, forRequest };
}

/** Whether the selected model may be sent them; `unknown` if the server could not say. */
export type AttachmentSupport = { state: 'checking' | 'yes' | 'unknown' } | { state: 'no'; reason: string };

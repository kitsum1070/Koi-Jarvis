import { useSyncExternalStore } from 'react';

/**
 * The chat runs one reply at a time. The running request is kept here rather
 * than in the message box component, so it is still known after the chat page
 * was left and opened again. A stopped reply keeps it until it has saved its
 * last words, so a new message cannot start while the old one is still
 * finishing and overwrite them. Components follow it with
 * useChatRequestRunning, so the send button and hints match it exactly.
 */
export interface ChatRequest {
  readonly controller: AbortController;
}

let current: ChatRequest | null = null;
const listeners = new Set<() => void>();

function changed(): void {
  for (const listener of listeners) listener();
}

/** Starts a request, or returns null while another one is still running. */
export function beginChatRequest(): ChatRequest | null {
  if (current) return null;
  current = { controller: new AbortController() };
  changed();
  return current;
}

/** Ends `request`. Ending a request that is no longer the running one changes nothing. */
export function endChatRequest(request: ChatRequest): void {
  if (current !== request) return;
  current = null;
  changed();
}

/** Stops the running request, if any. It still counts as running until it ends. */
export function abortChatRequest(): void {
  current?.controller.abort();
}

let closing = false;
if (typeof window !== 'undefined') {
  window.addEventListener('pagehide', () => { closing = true; });
  // A page the browser kept can be shown again.
  window.addEventListener('pageshow', () => { closing = false; });
}

/**
 * Whether the page is closing or reloading. Its requests fail then, which is
 * not a failure of the reply.
 */
export function pageClosing(): boolean {
  return closing;
}

export function chatRequestRunning(): boolean {
  return current !== null;
}

export function subscribeChatRequest(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Whether a request is running, re-rendering when that changes. */
export function useChatRequestRunning(): boolean {
  return useSyncExternalStore(subscribeChatRequest, chatRequestRunning, chatRequestRunning);
}

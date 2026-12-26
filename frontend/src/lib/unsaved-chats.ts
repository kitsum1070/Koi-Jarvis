import { ChatsError, saveChat, type ChatChanges } from './chats-api';

/**
 * Changes that did not reach Jarvis yet, kept in browser storage so that they
 * outlive the page. Each page writes under its own key: two tabs would
 * otherwise overwrite what the other could not save. The next page to load
 * sends them. Sending something twice changes nothing.
 */
const PREFIX = 'openjarvis-chats-unsaved-';
const newKey = () => PREFIX + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
let ownKey = newKey();

interface Kept {
  /** The chats file they belong to; empty if Jarvis never answered. */
  store: string;
  changes: Record<string, ChatChanges>;
}

let written = false;

/** Keeps `changes` in place of those kept before. False if there was no room. */
export function keepUnsaved(store: string, changes: Record<string, ChatChanges>): boolean {
  const any = Object.keys(changes).length > 0;
  if (!any && !written) return true;
  try {
    if (any) localStorage.setItem(ownKey, JSON.stringify({ store, changes } satisfies Kept));
    else localStorage.removeItem(ownKey);
    written = any;
    return true;
  } catch {
    return false;
  }
}

/** Leaves what this page kept for the server it belongs to, as if the page had closed. */
export function leaveKept(): void {
  ownKey = newKey();
  written = false;
}

function keptByOthers(): string[] {
  const keys: string[] = [];
  for (let i = 0; i < localStorage.length; i++) {
    const key = localStorage.key(i);
    if (key?.startsWith(PREFIX) && key !== ownKey) keys.push(key);
  }
  return keys;
}

/**
 * Sends what earlier pages could not save. Throws if Jarvis stops answering;
 * what was not sent stays. True if there was something to send.
 */
export async function sendKept(store: string): Promise<boolean> {
  let keys: string[] = [];
  try {
    keys = keptByOthers();
  } catch {
    return false; // This browser lets no page keep anything.
  }
  let sent = false;
  for (const key of keys) {
    const raw = localStorage.getItem(key);
    let kept: Kept;
    try {
      kept = JSON.parse(raw ?? '') as Kept;
      if (typeof kept.changes !== 'object' || !kept.changes) continue;
    } catch {
      continue;
    }
    if (kept.store && kept.store !== store) continue; // Another Jarvis's.
    let left = false;
    for (const [id, changes] of Object.entries(kept.changes)) {
      sent = true;
      try {
        await saveChat(id, changes);
      } catch (error) {
        if (!(error instanceof ChatsError)) throw error;
        if (error.status === 410) continue; // Deleted since.
        if (error.status !== 422) throw error;
        left = true;
      }
    }
    // The page that wrote it may still be open and have added to it.
    if (!left && localStorage.getItem(key) === raw) localStorage.removeItem(key);
  }
  return sent;
}

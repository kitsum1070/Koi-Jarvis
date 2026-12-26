import type { ChatMessage, Conversation } from '../types';
import { ChatsError, readAllChats, saveChat, type ChatList } from './chats-api';
import { serializeToolCallArguments } from './tool-call';

/**
 * The chats this browser kept before Jarvis kept them. They are copied to the
 * server and stay here as well, until the user deletes this copy. Copying is
 * safe to repeat: the server adds only what it does not have, and refuses
 * chats that were deleted.
 */
const OLD_KEY = 'openjarvis-conversations';
/** Which copy was moved to which server, so that it is not sent at every start. */
const MOVED_KEY = 'openjarvis-chats-moved';

interface Moved {
  store: string;
  /** Of the copy as it was. A page of an older version can still add to it. */
  print: string;
  /** Titles of chats the server refused. */
  refused: string[];
}

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function hasOldCopy(): boolean {
  return read(OLD_KEY) !== null;
}

/** A short text that differs when `text` does (FNV-1a, and the length). */
function print(text: string): string {
  let hash = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) hash = Math.imul(hash ^ text.charCodeAt(i), 0x01000193);
  return `${text.length}-${(hash >>> 0).toString(36)}`;
}

/** The same, for when browser storage has no room for it. */
let noted: Moved | null = null;

function movedCopy(): Moved | null {
  if (noted) return noted;
  try {
    const moved = JSON.parse(read(MOVED_KEY) ?? 'null');
    return moved && Array.isArray(moved.refused) ? moved : null;
  } catch {
    return null;
  }
}

function setMoved(moved: Moved): void {
  noted = moved;
  try {
    localStorage.setItem(MOVED_KEY, JSON.stringify(moved));
  } catch {
    // Storage is full. The copy is sent again at the next start, which changes nothing.
  }
}

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value) ? value as Record<string, unknown> : null;
}

const time = (value: unknown, otherwise: number) =>
  typeof value === 'number' && value >= 0 && value <= 8.64e15 ? Math.trunc(value) : otherwise;
const text = (value: unknown, otherwise: string) => typeof value === 'string' && value ? value : otherwise;

/** A chat as the server takes it. The same chat always gives the same result. */
function readable(id: string, value: unknown): Conversation {
  const chat = record(value) ?? {};
  const createdAt = time(chat.createdAt, 0);
  const seen = new Set<string>();
  const messages = (Array.isArray(chat.messages) ? chat.messages : []).map((item, index) => {
    const message = { ...record(item) } as unknown as ChatMessage;
    message.id = text(message.id, `message-${index}`);
    // Two with one ID would become one on the server.
    if (seen.has(message.id)) message.id = `${message.id}-${index}`;
    seen.add(message.id);
    if (Array.isArray(message.toolCalls)) {
      message.toolCalls = message.toolCalls.map((call) => ({ ...call, arguments: serializeToolCallArguments(call?.arguments) }));
    }
    return message;
  });
  return {
    id,
    title: text(chat.title, 'New chat'),
    model: text(chat.model, 'default'),
    createdAt,
    updatedAt: time(chat.updatedAt, createdAt),
    messages,
  };
}

function parse(raw: string): { chats: Conversation[]; activeId: string | null } | null {
  try {
    const old = record(JSON.parse(raw));
    const conversations = record(old?.conversations);
    if (!old || !conversations) return null;
    return {
      chats: Object.entries(conversations).map(([id, chat]) => readable(id, chat)),
      activeId: typeof old.activeId === 'string' ? old.activeId : null,
    };
  } catch {
    return null;
  }
}

/** The chat that was open last when this browser still kept them. */
export function oldActiveId(): string | null {
  const raw = read(OLD_KEY);
  return raw === null ? null : parse(raw)?.activeId ?? null;
}

export function needsMove(store: string): boolean {
  const raw = read(OLD_KEY);
  const moved = movedCopy();
  return raw !== null && (moved?.store !== store || moved.print !== print(raw));
}

/**
 * Copies this browser's chats to the server. If Jarvis stops answering halfway
 * this throws, and the next start copies all of them again.
 */
export async function moveOldChats(store: string): Promise<{ moved: number; refused: string[] }> {
  const raw = read(OLD_KEY);
  if (raw === null) return { moved: 0, refused: [] };
  const chats = parse(raw)?.chats ?? [];
  const refused: string[] = [];
  let moved = 0;
  for (const { id, ...chat } of chats) {
    try {
      await saveChat(id, chat);
      moved += 1;
    } catch (error) {
      if (!(error instanceof ChatsError)) throw error;
      if (error.status === 410) continue; // Deleted since, and stays deleted.
      if (error.status !== 413 && error.status !== 422) throw error;
      refused.push(chat.title);
    }
  }
  setMoved({ store, print: print(raw), refused });
  return { moved, refused };
}

export interface OldCopyCheck {
  /** Chats and messages in this browser's copy. */
  chats: number;
  messages: number;
  /** How many of those chats have been deleted since. */
  deleted: number;
  /** Titles of chats of which Jarvis lacks something. */
  missing: string[];
}

/** The server puts the same sign in place of half a character. */
const whole = (value: unknown) => JSON.stringify(value, (_key, item) =>
  typeof item === 'string' ? item.replace(/\p{Surrogate}/gu, '\uFFFD') : item);

function compare(chats: Conversation[], server: ChatList<Conversation>): OldCopyCheck {
  const there = new Map(server.chats.map((chat) => [chat.id, new Map(chat.messages.map((m) => [m.id, whole(m)]))]));
  const deleted = new Set(server.deleted);
  const result: OldCopyCheck = { chats: chats.length, messages: 0, deleted: 0, missing: [] };
  for (const chat of chats) {
    result.messages += chat.messages.length;
    const messages = there.get(chat.id);
    if (!messages && deleted.has(chat.id)) result.deleted += 1;
    else if (!messages || chat.messages.some((m) => messages.get(m.id) !== whole(m))) result.missing.push(chat.title);
  }
  return result;
}

/** Compares every message of this browser's copy with what Jarvis has. */
export async function checkOldCopy(): Promise<OldCopyCheck> {
  const old = parse(read(OLD_KEY) ?? '');
  if (!old) throw new Error('The older copy in this browser cannot be read. Export it to keep it.');
  return compare(old.chats, await readAllChats());
}

/** Sends the copy again at the next load, even if it was moved before. */
export function moveAgain(): void {
  noted = null;
  localStorage.removeItem(MOVED_KEY);
}

/** Takes chats the user deleted out of this browser's copy too. */
export function forgetInOldCopy(ids: Iterable<string>): void {
  const raw = read(OLD_KEY);
  if (raw === null) return;
  try {
    const old = JSON.parse(raw);
    let changed = false;
    for (const id of ids) {
      if (!Object.prototype.hasOwnProperty.call(old.conversations, id)) continue;
      delete old.conversations[id];
      if (old.activeId === id) old.activeId = null;
      changed = true;
    }
    if (!changed) return;
    const next = JSON.stringify(old);
    const moved = movedCopy();
    localStorage.setItem(OLD_KEY, next);
    if (moved?.print === print(raw)) setMoved({ ...moved, print: print(next) });
  } catch {
    // Unreadable. The server still refuses the chat if this copy is ever sent.
  }
}

/** Deletes this browser's copy. Only ever on the user's word. */
export function deleteOldCopy(): void {
  noted = null;
  localStorage.removeItem(OLD_KEY);
  localStorage.removeItem(MOVED_KEY);
}

/** This browser's copy as it is, for a file. */
export function oldCopyText(): string {
  return read(OLD_KEY) ?? '';
}

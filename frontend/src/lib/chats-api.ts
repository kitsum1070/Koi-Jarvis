import type { ChatMessage, Conversation, ConversationSummary } from '../types';
import { apiFetch } from './api';

/** New or changed messages of one chat. The server adds them and removes nothing. */
export interface ChatChanges {
  /** Left out if it did not change. */
  title?: string;
  model: string;
  createdAt: number;
  updatedAt: number;
  messages: ChatMessage[];
}

export interface ChatList<Chat = ConversationSummary> {
  /** Which chats file answered. A file started afresh has another one. */
  store: string;
  /**
   * Changes when a backup was put back after the chats were lost. Chats moved
   * there since that backup may be missing.
   */
  restored: string;
  /**
   * Since when the trace of a request says which chat it is from, or 0 if all
   * do. Traces from before stay when their chat is deleted.
   */
  tracesSince?: number;
  chats: Chat[];
  /** IDs of chats that were deleted. */
  deleted: string[];
}

export class ChatsError extends Error {
  /** The HTTP status, or 0 if Jarvis did not answer. */
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request(path: string, init: RequestInit = {}): Promise<unknown> {
  let response: Response;
  try {
    response = await apiFetch(`/v1/chats${path}`, {
      ...init,
      ...(init.body ? { headers: { 'Content-Type': 'application/json' } } : {}),
    });
  } catch {
    throw new ChatsError(0, 'Jarvis is not answering.');
  }
  let answer: unknown;
  try {
    answer = await response.json();
  } catch {
    // Not from this part of Jarvis: a proxy, or a version without chats.
    throw new ChatsError(response.ok ? 0 : response.status, 'Jarvis did not answer as expected.');
  }
  if (response.ok) return answer;
  const detail = (answer as { detail?: unknown } | null)?.detail;
  throw new ChatsError(response.status, typeof detail === 'string' ? detail : `Jarvis refused this (${response.status}).`);
}

const pathOf = (id: string) => `/${encodeURIComponent(id)}`;

/** Browsers refuse a request that may outlive its page above 64 KiB. */
const KEEPALIVE_MAX = 60_000;

export async function listChats(): Promise<ChatList> {
  return await request('') as ChatList;
}

export async function readAllChats(): Promise<ChatList<Conversation>> {
  return await request('?with_messages=true') as ChatList<Conversation>;
}

export async function readChat(id: string): Promise<Conversation> {
  return await request(pathOf(id)) as Conversation;
}

export async function saveChat(id: string, changes: ChatChanges): Promise<void> {
  const body = JSON.stringify(changes);
  // In bytes at most three times the length.
  await request(pathOf(id), { method: 'PUT', body, keepalive: body.length * 3 < KEEPALIVE_MAX });
}

export async function deleteChat(id: string): Promise<void> {
  await request(pathOf(id), { method: 'DELETE' });
}

export async function replaceAllChats(chats: Conversation[]): Promise<void> {
  await request('', { method: 'PUT', body: JSON.stringify({ chats }) });
}

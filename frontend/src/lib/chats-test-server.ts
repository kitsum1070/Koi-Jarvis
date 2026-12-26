import { vi } from 'vitest';
import type { ChatMessage, Conversation } from '../types';

/** For tests: answers /v1/chats like the Jarvis server (src/openjarvis/chats/store.py) does. */
export class ChatsServer {
  store = 'store-1';
  restored = '';
  tracesSince = 0;
  chats = new Map<string, Conversation>();
  deleted = new Set<string>();
  savedAt = new Map<string, number>();
  /** An HTTP status to refuse with, 0 for no answer, or null to work. Asked for every request. */
  fault: (method: string, id: string) => number | null = () => null;
  requests: Array<{ method: string; id: string }> = [];

  install(): void {
    vi.stubGlobal('fetch', async (url: string, init: RequestInit = {}) => {
      if (!url.includes('/v1/chats')) return new Response('{}', { status: 404 });
      return this.answer(url, init.method ?? 'GET', init.body ? JSON.parse(String(init.body)) : null);
    });
  }

  private answer(url: string, method: string, body: any): Response {
    const [path, query] = url.slice(url.indexOf('/v1/chats') + 9).split('?');
    const id = decodeURIComponent(path.slice(1));
    this.requests.push({ method, id });
    const fault = this.fault(method, id);
    if (fault === 0) throw new TypeError('Failed to fetch');
    if (fault) return Response.json({ detail: 'refused' }, { status: fault });
    if (method === 'GET' && !id) {
      const chats = [...this.chats.values()].sort((a, b) => b.updatedAt - a.updatedAt);
      return Response.json({
        store: this.store,
        restored: this.restored,
        tracesSince: this.tracesSince,
        chats: query ? chats : chats.map(({ messages, ...chat }) => ({ ...chat, messageCount: messages.length })),
        deleted: [...this.deleted],
      });
    }
    if (method === 'GET') {
      const chat = this.chats.get(id);
      return chat ? Response.json(chat) : Response.json({ detail: 'none' }, { status: 404 });
    }
    if (method === 'DELETE') {
      this.deleted.add(id);
      return Response.json({ deleted: this.chats.delete(id) });
    }
    if (!id) {
      for (const old of this.chats.keys()) this.deleted.add(old);
      this.chats.clear();
      for (const chat of body.chats) {
        this.deleted.delete(chat.id);
        this.chats.set(chat.id, chat);
      }
      return Response.json({ count: body.chats.length });
    }
    if (this.deleted.has(id)) return Response.json({ detail: 'This chat was deleted.' }, { status: 410 });
    const chat = this.chats.get(id) ?? { ...body, id, title: 'New chat', updatedAt: 0, messages: [] };
    if (body.updatedAt >= chat.updatedAt) Object.assign(chat, { title: body.title ?? chat.title, model: body.model });
    chat.updatedAt = Math.max(chat.updatedAt, body.updatedAt);
    for (const message of body.messages as ChatMessage[]) {
      const key = `${id}/${message.id}`;
      const index = chat.messages.findIndex((m: ChatMessage) => m.id === message.id);
      if (index >= 0 && body.updatedAt < (this.savedAt.get(key) ?? 0)) continue;
      if (index === -1) chat.messages.push(message);
      else chat.messages[index] = message;
      this.savedAt.set(key, body.updatedAt);
    }
    this.chats.set(id, chat);
    return Response.json({ messageCount: chat.messages.length });
  }

  texts(id: string): string[] {
    return this.chats.get(id)?.messages.map((m) => m.content) ?? [];
  }
}

export class MemoryStorage {
  full = false;
  private values = new Map<string, string>();

  get length(): number { return this.values.size; }
  key(index: number): string | null { return [...this.values.keys()][index] ?? null; }
  getItem(key: string): string | null { return this.values.get(key) ?? null; }
  removeItem(key: string): void { this.values.delete(key); }
  setItem(key: string, value: string): void {
    if (this.full) throw new DOMException('full', 'QuotaExceededError');
    this.values.set(key, String(value));
  }
}

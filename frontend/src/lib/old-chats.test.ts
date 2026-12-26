import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ChatsServer, MemoryStorage } from './chats-test-server';

const KEY = 'openjarvis-conversations';
let server: ChatsServer;
let storage: MemoryStorage;

beforeEach(() => {
  server = new ChatsServer();
  server.install();
  storage = new MemoryStorage();
  vi.stubGlobal('localStorage', storage);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const chat = (id: string, ...texts: string[]) => ({
  id, title: `Chat ${id}`, model: 'm', createdAt: 1, updatedAt: 10,
  messages: texts.map((content, i) => ({ id: `${id}${i}`, role: 'user', content, timestamp: i })) as unknown[],
});

function keepOld(...chats: Array<ReturnType<typeof chat>>): string {
  const text = JSON.stringify({ version: 1, activeId: chats[0]?.id ?? null, conversations: Object.fromEntries(chats.map((c) => [c.id, c])) });
  storage.setItem(KEY, text);
  return text;
}

async function openPage() {
  vi.resetModules();
  const page = { ...await import('./chats'), ...await import('./old-chats') };
  const { useAppStore } = await import('./store');
  const result = await page.loadChats();
  return { ...page, result, get state() { return useAppStore.getState(); } };
}

describe('moving the chats a browser kept', () => {
  it('copies all of them, opens the same chat and leaves the copy alone', async () => {
    const before = keepOld(chat('a', 'one', 'two'), chat('b', 'three'));
    const page = await openPage();
    expect(page.result).toEqual({ moved: 2, refused: [] });
    expect(page.state.activeId).toBe('a');
    expect(page.state.messages.map((m) => m.content)).toEqual(['one', 'two']);
    expect(storage.getItem(KEY)).toBe(before);
    expect(await page.checkOldCopy()).toEqual({ chats: 2, messages: 3, deleted: 0, missing: [] });
  });

  it('does it once, not at every start', async () => {
    keepOld(chat('a', 'one'));
    await openPage();
    server.requests = [];
    expect((await openPage()).result).toBeNull();
    expect(server.requests.some((r) => r.method === 'PUT')).toBe(false);
  });

  it('starts again after it stopped halfway, without doubling anything', async () => {
    vi.useFakeTimers();
    keepOld(chat('a', 'one'), chat('b', 'two'), chat('c', 'three'));
    server.fault = (method, id) => (method === 'PUT' && id === 'b' ? 0 : null);
    const page = await openPage();
    expect([...server.chats.keys()]).toEqual(['a']);
    expect(page.state.chatsStatus).toBe('unavailable');

    server.fault = () => null;
    await vi.advanceTimersByTimeAsync(2000);
    expect(page.state.chatsStatus).toBe('ready');
    expect(['a', 'b', 'c'].map((id) => server.texts(id))).toEqual([['one'], ['two'], ['three']]);
  });

  it('adds the chats of a second browser to those of the first', async () => {
    keepOld(chat('a', 'one'));
    await openPage();
    storage = new MemoryStorage();
    vi.stubGlobal('localStorage', storage);
    keepOld(chat('b', 'two'));
    const second = await openPage();
    expect(second.state.conversations.map((c) => c.id).sort()).toEqual(['a', 'b']);
  });

  it('moves them again to a chats file started afresh, such as after a test profile', async () => {
    keepOld(chat('a', 'one'));
    server.store = 'test-profile';
    await openPage();
    server = new ChatsServer();
    server.install();
    expect((await openPage()).result?.moved).toBe(1);
  });

  it('moves them again, also from an open page, when a backup took the place of lost chats', async () => {
    keepOld(chat('a', 'one'));
    const page = await openPage();
    server.chats.clear(); // The backup is from before the move.
    server.restored = 'after-damage';
    expect(await page.loadChats()).toEqual({ moved: 1, refused: [] });
    expect(server.texts('a')).toEqual(['one']);
    expect((await openPage()).result).toBeNull();
  });

  it('brings what an older page wrote later, and never undoes a newer message', async () => {
    keepOld(chat('a', 'one'));
    const page = await openPage();
    page.state.addMessage('a', { id: 'new', role: 'user', content: 'here', timestamp: 1 });
    await new Promise((resolve) => setTimeout(resolve, 20));
    keepOld(chat('a', 'one', 'from an old page'));
    await page.loadChats();
    expect(server.texts('a')).toEqual(['one', 'here', 'from an old page']);
    expect(page.state.messages.map((m) => m.content)).toEqual(server.texts('a'));
  });

  it('goes on without a chat Jarvis refuses, and names it', async () => {
    keepOld(chat('a', 'one'), chat('b', 'two'), chat('c', 'three'));
    server.fault = (method, id) => (method === 'PUT' && id === 'b' ? 422 : null);
    const page = await openPage();
    expect(page.result).toEqual({ moved: 2, refused: ['Chat b'] });
    expect((await page.checkOldCopy()).missing).toEqual(['Chat b']);

    server.fault = () => null;
    page.moveAgain();
    await page.loadChats();
    expect((await page.checkOldCopy()).missing).toEqual([]);
  });

  it('works when the browser has no room to note that it is done', async () => {
    keepOld(chat('a', 'one'));
    storage.full = true;
    const page = await openPage();
    expect(page.state.chatsStatus).toBe('ready');
    expect(server.texts('a')).toEqual(['one']);
    server.requests = [];
    await page.loadChats();
    expect(server.requests.some((r) => r.method === 'PUT')).toBe(false);
  });

  it('accepts chats with gaps, and tool calls saved as objects', async () => {
    const odd = { ...chat('a'), title: undefined, model: '', updatedAt: null, messages: [
      { role: 'user', content: 'no id' },
      { id: 'x', role: 'assistant', content: '', toolCalls: [{ id: 't', tool: 'web_search', arguments: { query: 'python' }, status: 'success' }] },
      { id: 'x', role: 'user', content: 'same id' },
    ] };
    keepOld(odd as unknown as ReturnType<typeof chat>);
    const page = await openPage();
    expect(server.texts('a')).toEqual(['no id', '', 'same id']);
    expect(server.chats.get('a')?.messages[1].toolCalls?.[0].arguments).toBe('{"query":"python"}');
    expect((await page.checkOldCopy()).missing).toEqual([]);
  });

  it('leaves a copy it cannot read where it is', async () => {
    storage.setItem(KEY, '{broken');
    const page = await openPage();
    expect(page.state.chatsStatus).toBe('ready');
    expect(storage.getItem(KEY)).toBe('{broken');
    await expect(page.checkOldCopy()).rejects.toThrow('cannot be read');
  });
});

describe('deleting', () => {
  it('takes the chat out of this copy too, and it never comes back', async () => {
    keepOld(chat('a', 'one'), chat('b', 'two'));
    const page = await openPage();
    await page.state.deleteConversation('a');
    expect(storage.getItem(KEY)).not.toContain('one');
    expect(storage.getItem(KEY)).toContain('two');
    server.requests = [];
    expect((await openPage()).state.conversations.map((c) => c.id)).toEqual(['b']);
    expect(server.requests.some((r) => r.method === 'PUT')).toBe(false);
  });

  it('is not undone by the copy of another browser, which tells it from a lost chat', async () => {
    server.deleted.add('a');
    keepOld(chat('a', 'one'), chat('b', 'two'));
    const page = await openPage();
    expect([...server.chats.keys()]).toEqual(['b']);
    expect(await page.checkOldCopy()).toEqual({ chats: 2, messages: 2, deleted: 1, missing: [] });
  });
});

describe('comparing', () => {
  it('finds a chat or a single message that Jarvis lacks', async () => {
    keepOld(chat('a', 'one', 'two'), chat('b', 'three'));
    const page = await openPage();
    server.chats.get('a')!.messages.pop();
    server.chats.delete('b');
    expect((await page.checkOldCopy()).missing).toEqual(['Chat a', 'Chat b']);
  });

  it('takes the replacement of half an emoji for the same text', async () => {
    keepOld(chat('a', 'cut \ud83d'));
    const page = await openPage();
    server.chats.get('a')!.messages[0].content = 'cut \ufffd';
    expect((await page.checkOldCopy()).missing).toEqual([]);
  });

  it('deletes the copy only when told to', async () => {
    keepOld(chat('a', 'one'));
    const page = await openPage();
    await page.checkOldCopy();
    expect(page.hasOldCopy()).toBe(true);
    page.deleteOldCopy();
    expect(page.hasOldCopy()).toBe(false);
    expect((await openPage()).state.messages.map((m) => m.content)).toEqual(['one']);
  });
});

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ChatMessage } from '../types';
import { newReply } from './chat-reply';
import { ChatsServer, MemoryStorage } from './chats-test-server';

let server: ChatsServer;
let storage: MemoryStorage;

beforeEach(() => {
  vi.useFakeTimers({ now: 1_800_000_000_000 });
  server = new ChatsServer();
  server.install();
  storage = new MemoryStorage();
  vi.stubGlobal('localStorage', storage);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/** A page: its own copy of the modules, as in another tab. */
async function openPage() {
  vi.resetModules();
  const chats = await import('./chats');
  const { useAppStore } = await import('./store');
  return { ...chats, store: useAppStore, get state() { return useAppStore.getState(); } };
}

async function loadedPage() {
  const page = await openPage();
  await page.loadChats();
  return page;
}

const settle = (ms = 0) => vi.advanceTimersByTimeAsync(ms);
const user = (content: string, id = content): ChatMessage => ({ id, role: 'user', content, timestamp: 1 });
const reply = (content = '', id = 'reply'): ChatMessage => ({ id, role: 'assistant', content, timestamp: 2 });
const shown = (page: { state: { messages: ChatMessage[] } }) => page.state.messages.map((m) => m.content);

describe('saving', () => {
  it('sends a message at once and a growing reply about once a second', async () => {
    const page = await loadedPage();
    const id = page.state.createConversation('m');
    expect(page.state.addMessage(id, user('How cold is it?'))).toBe(true);
    page.state.addMessage(id, reply());
    await settle();
    expect(server.texts(id)).toEqual(['How cold is it?', '']);
    expect(server.chats.get(id)?.title).toBe('How cold is it?');

    server.requests = [];
    for (let i = 1; i <= 20; i++) {
      page.state.updateReply(id, 'reply', 'x'.repeat(i));
      await settle(100);
    }
    expect(shown(page)[1]).toBe('x'.repeat(20));
    expect(server.requests.length).toBeLessThanOrEqual(3);
    await settle(1000);
    expect(server.texts(id)[1]).toBe('x'.repeat(20));
    expect(page.state.saveProblem).toBeNull();

    page.state.updateReply(id, 'reply', 'finished');
    page.state.resetStream();
    await settle();
    expect(server.texts(id)[1]).toBe('finished');
  });

  it('keeps earlier messages the same objects while a reply grows', async () => {
    const page = await loadedPage();
    const id = page.state.createConversation('m');
    page.state.addMessage(id, user('hi'));
    page.state.addMessage(id, reply());
    const [question, empty] = page.state.messages;
    page.state.updateReply(id, 'reply', 'Hel');
    expect(page.state.messages[0]).toBe(question);
    expect(page.state.messages[1]).not.toBe(empty);
    expect(empty.content).toBe('');
  });

  it('does not tell Jarvis of a chat without messages', async () => {
    const page = await loadedPage();
    const id = page.state.createConversation('m');
    await settle(5000);
    expect(server.chats.size).toBe(0);
    await page.loadChats();
    expect(page.state.conversations.map((c) => c.id)).toEqual([id]);
    expect(await page.state.deleteConversation(id)).toBe(true);
    expect(server.requests.some((r) => r.method === 'DELETE')).toBe(false);
  });

  it('cuts a title between characters, not in the middle of an emoji', async () => {
    const page = await loadedPage();
    const id = page.state.createConversation('m');
    page.state.addMessage(id, user('😀'.repeat(60)));
    expect(page.state.conversations[0].title).toBe(`${'😀'.repeat(50)}...`);
  });

  it('tries again by itself when Jarvis was not answering, and says so meanwhile', async () => {
    const page = await loadedPage();
    const id = page.state.createConversation('m');
    server.fault = () => 0;
    page.state.addMessage(id, user('hello'));
    await settle();
    expect(page.state.saveProblem).toBe('waiting');
    expect(shown(page)).toEqual(['hello']);

    server.fault = () => null;
    await settle(5000);
    expect(server.texts(id)).toEqual(['hello']);
    expect(page.state.saveProblem).toBeNull();
    expect([...Array(storage.length)].map((_, i) => storage.key(i)).filter((k) => k?.includes('unsaved'))).toEqual([]);
  });

  it('says that the page has to stay open if this browser has no room either', async () => {
    const page = await loadedPage();
    const id = page.state.createConversation('m');
    server.fault = () => 503;
    storage.full = true;
    page.state.addMessage(id, user('hello'));
    await settle();
    expect(page.state.saveProblem).toBe('page-only');
  });

  it('saves the other chats when one is refused', async () => {
    const page = await loadedPage();
    const bad = page.state.createConversation('m');
    server.fault = (_method, id) => (id === bad ? 422 : null);
    page.state.addMessage(bad, user('refused'));
    const good = page.state.createConversation('m');
    page.state.addMessage(good, user('fine'));
    await settle(1000);
    expect(server.texts(good)).toEqual(['fine']);
    expect(page.state.saveProblem).toBe('waiting');
  });
});

describe('a page that closes', () => {
  it('leaves what was not saved for the next page', async () => {
    const page = await loadedPage();
    const id = page.state.createConversation('m');
    page.state.addMessage(id, user('question'));
    page.state.addMessage(id, reply());
    await settle();
    server.fault = () => 0;
    page.state.updateReply(id, 'reply', 'the whole reply');
    page.leavePage();
    await settle();

    server.fault = () => null;
    const next = await loadedPage();
    expect(server.texts(id)).toEqual(['question', 'the whole reply']);
    expect(shown(next)).toEqual(['question', 'the whole reply']);
  });

  it('leaves a reply that the page closed in the middle of marked as unfinished', async () => {
    const page = await loadedPage();
    const id = page.state.createConversation('m');
    page.state.addMessage(id, user('q'));
    page.state.addMessage(id, newReply('reply'));
    page.state.updateReply(id, 'reply', 'The first half');
    page.leavePage();
    await settle();

    const next = await loadedPage();
    expect(next.state.messages[1]).toMatchObject({ content: 'The first half', outcome: { kind: 'unfinished' } });

    // One that ends in time is not.
    next.state.addMessage(id, newReply('second'));
    next.state.updateReply(id, 'second', 'Whole', undefined, undefined, undefined, undefined, undefined, undefined, null);
    next.leavePage();
    await settle();
    expect(server.chats.get(id)?.messages[2]).not.toHaveProperty('outcome');
  });

  it('does not bring back a chat deleted meanwhile, or send one to another Jarvis', async () => {
    const page = await loadedPage();
    const [deleted, kept] = ['a', 'b'].map((text) => {
      const id = page.state.createConversation('m');
      page.state.addMessage(id, user(text));
      return id;
    });
    server.fault = () => 0;
    page.leavePage();
    await settle();
    server.fault = () => null;
    server.deleted.add(deleted);

    const real = server;
    server = new ChatsServer();
    server.store = 'a-test-profile';
    server.install();
    await loadedPage();
    expect(server.chats.size).toBe(0);

    server = real;
    server.install();
    await loadedPage();
    expect([...server.chats.keys()]).toEqual([kept]);
  });
});

describe('two tabs', () => {
  it('both add to one chat and nothing is lost', async () => {
    const one = await loadedPage();
    const id = one.state.createConversation('m');
    one.state.addMessage(id, user('start'));
    await settle();
    const two = await loadedPage();
    expect(shown(two)).toEqual(['start']);

    one.state.addMessage(id, user('from one'));
    two.state.addMessage(id, user('from two'));
    await settle();
    expect(server.texts(id)).toEqual(['start', 'from one', 'from two']);

    await one.loadChats();
    await two.loadChats();
    expect(shown(one)).toEqual(server.texts(id));
    expect(shown(two)).toEqual(server.texts(id));
  });

  it('keep the replies they are both writing apart', async () => {
    const one = await loadedPage();
    const id = one.state.createConversation('m');
    one.state.addMessage(id, user('from one'));
    one.state.addMessage(id, reply('', 'reply one'));
    one.state.updateReply(id, 'reply one', 'Half of');
    await settle(1000);

    const two = await loadedPage();
    two.state.addMessage(id, user('from two'));
    two.state.addMessage(id, reply('', 'reply two'));
    two.state.updateReply(id, 'reply two', 'Answer for two', undefined, undefined, undefined, undefined, undefined, undefined, null);
    await settle(1000);
    await one.loadChats(); // the first tab is looked at again

    one.state.updateReply(id, 'reply one', 'Half of the answer for one');
    await settle(1000);

    const texts = ['from one', 'Half of the answer for one', 'from two', 'Answer for two'];
    expect(server.texts(id)).toEqual(texts);
    expect(shown(one)).toEqual(texts);
  });

  it('sees what the other wrote, also after writing later itself', async () => {
    const one = await loadedPage();
    const id = one.state.createConversation('m');
    one.state.addMessage(id, user('from one'));
    await settle();
    const two = await loadedPage();
    two.state.addMessage(id, user('from two'));
    two.state.addMessage(id, reply('', 'reply two'));
    two.state.updateReply(id, 'reply two', 'Half');
    await settle(1000);
    await one.loadChats();
    expect(shown(one)).toEqual(['from one', 'from two', 'Half']);
    const [first] = one.state.messages;

    two.state.updateReply(id, 'reply two', 'Half and the rest');
    await settle(1000);
    one.state.addMessage(id, user('one again'));
    await settle();
    await one.loadChats();
    expect(shown(one)).toEqual(['from one', 'from two', 'Half and the rest', 'one again']);
    // What did not change is not drawn again.
    expect(one.state.messages[0]).toBe(first);
  });

  it('follows a reply the other is still writing until it ends', async () => {
    const one = await loadedPage();
    const id = one.state.createConversation('m');
    one.state.addMessage(id, user('q'));
    one.state.addMessage(id, newReply('reply'));
    one.state.updateReply(id, 'reply', 'Half');
    await settle(1000);
    const two = await loadedPage();
    expect(two.state.messages[1]).toMatchObject({ content: 'Half', outcome: { kind: 'unfinished' } });

    one.state.updateReply(id, 'reply', 'Half and the rest', undefined, undefined, undefined, undefined, undefined, undefined, null);
    await settle(3000);
    expect(shown(two)).toEqual(['q', 'Half and the rest']);
    expect(two.state.messages[1]).not.toHaveProperty('outcome');
    server.requests = [];
    await settle(60_000);
    expect(server.requests).toEqual([]);
  });

  it('stops following a reply that was cut short', async () => {
    const one = await loadedPage();
    const id = one.state.createConversation('m');
    one.state.addMessage(id, user('q'));
    one.state.addMessage(id, newReply('reply'));
    await settle();
    const two = await loadedPage();
    await settle(200_000);
    server.requests = [];
    await settle(60_000);
    expect(server.requests).toEqual([]);
    expect(two.state.messages[1].outcome).toEqual({ kind: 'unfinished' });

    // The page that writes a reply does not follow its own.
    await one.loadChats();
    server.requests = [];
    await settle(10_000);
    expect(server.requests).toEqual([]);
  });

  it('a chat deleted in one stays deleted, and the other says so', async () => {
    const one = await loadedPage();
    const id = one.state.createConversation('m');
    one.state.addMessage(id, user('start'));
    await settle();
    const two = await loadedPage();

    expect(await one.state.deleteConversation(id)).toBe(true);
    expect(two.state.addMessage(id, user('still typing'))).toBe(true);
    await settle();

    expect(server.chats.size).toBe(0);
    expect(two.state.saveProblem).toBe('deleted');
    expect(shown(two)).toEqual(['start', 'still typing']);
    expect(two.state.addMessage(id, user('more'))).toBe(false);
    two.state.createConversation('m');
    expect(two.state.conversations.some((c) => c.id === id)).toBe(false);
    expect(two.state.saveProblem).toBeNull();
  });

  it('shows a deleted chat as usual again when a restored backup brings it back', async () => {
    const page = await loadedPage();
    const id = page.state.createConversation('m');
    page.state.addMessage(id, user('hello'));
    await settle();
    const chat = server.chats.get(id)!;
    server.chats.delete(id);
    server.deleted.add(id);
    await page.loadChats();
    expect(page.state.saveProblem).toBe('deleted');

    server.deleted.clear();
    server.chats.set(id, chat);
    await page.loadChats();
    expect(page.state.saveProblem).toBeNull();
    expect(page.state.addMessage(id, user('back again'))).toBe(true);
    await settle();
    expect(server.texts(id)).toEqual(['hello', 'back again']);
  });

  it('finds out about a deleted chat when the tab is looked at again', async () => {
    const one = await loadedPage();
    const id = one.state.createConversation('m');
    one.state.addMessage(id, user('start'));
    await settle();
    const two = await loadedPage();
    await one.state.deleteConversation(id);
    await two.loadChats();
    expect(two.state.saveProblem).toBe('deleted');
    expect(two.state.addMessage(id, user('more'))).toBe(false);
  });

  it('keeps a reply running in the background when the list is read again', async () => {
    const one = await loadedPage();
    const id = one.state.createConversation('m');
    one.state.addMessage(id, user('q'));
    one.state.addMessage(id, reply());
    await settle();
    one.state.createConversation('m');
    const two = await loadedPage();
    two.state.selectConversation(id);
    await settle();
    two.state.addMessage(id, user('from two'));
    await settle();

    await one.loadChats();
    one.state.updateReply(id, 'reply', 'finished');
    await settle(1000);
    expect(server.texts(id)).toEqual(['q', 'finished', 'from two']);
    one.state.selectConversation(id);
    await settle();
    expect(shown(one)).toEqual(['q', 'finished', 'from two']);
  });
});

describe('Jarvis not answering', () => {
  it('says so instead of showing an empty list, and recovers by itself', async () => {
    server.chats.set('a', { id: 'a', title: 'A', model: 'm', createdAt: 1, updatedAt: 1, messages: [user('hi')] });
    storage.setItem('openjarvis-active-chat', 'a');
    server.fault = () => 0;
    const page = await loadedPage();
    expect([page.state.chatsStatus, page.state.messagesStatus]).toEqual(['unavailable', 'failed']);
    expect(page.state.addMessage('a', user('x'))).toBe(false);

    server.fault = () => null;
    await settle(2000);
    expect([page.state.chatsStatus, page.state.messagesStatus]).toEqual(['ready', 'ready']);
    expect(shown(page)).toEqual(['hi']);
  });

  it('gives the reason Jarvis gives', async () => {
    server.fault = () => 503;
    const page = await loadedPage();
    expect([page.state.chatsStatus, page.state.chatsProblem]).toEqual(['unavailable', 'refused']);
  });

  it('keeps showing the chats there are when it stops later', async () => {
    const page = await loadedPage();
    const id = page.state.createConversation('m');
    page.state.addMessage(id, user('hi'));
    await settle();
    server.fault = () => 0;
    await page.loadChats();
    expect(page.state.chatsStatus).toBe('ready');
    expect(shown(page)).toEqual(['hi']);
    expect(await page.state.deleteConversation(id)).toBe(false);
    expect(page.state.conversations).toHaveLength(1);
  });

  it('does not take the web page an older Jarvis answers with for an empty list', async () => {
    vi.stubGlobal('fetch', async () => new Response('<!doctype html>', { status: 200 }));
    const page = await loadedPage();
    expect(page.state.chatsStatus).toBe('unavailable');
  });
});

describe('another chats file on the same address', () => {
  it('does not mix the two, and keeps what the first one still lacks', async () => {
    const page = await loadedPage();
    const id = page.state.createConversation('m');
    page.state.addMessage(id, user('saved'));
    await settle();
    server.fault = () => 0;
    page.state.addMessage(id, user('not saved yet'));
    await settle();

    const real = server;
    server = new ChatsServer();
    server.store = 'a-test-profile';
    server.install();
    await page.loadChats();
    await settle(60_000);
    expect(server.chats.size).toBe(0);
    expect(page.state.conversations).toEqual([]);
    expect(page.state.saveProblem).toBeNull();

    server = real;
    server.fault = () => null;
    server.install();
    await page.loadChats();
    expect(server.texts(id)).toEqual(['saved', 'not saved yet']);
  });
});

describe('traces from before they named their chat', () => {
  const SINCE = Date.UTC(2026, 11, 23, 12);

  it('are mentioned for a chat that began earlier, with the day', async () => {
    server.tracesSince = SINCE;
    const page = await loadedPage();

    const note = page.olderTracesNote(SINCE - 1);

    expect(note).toBe(` Traces from before ${new Date(SINCE).toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' })} stay, because they do not say which chat they are from.`);
    expect(note).toContain('2026');
  });

  it('are not mentioned for a chat that began later, or when there are none', async () => {
    server.tracesSince = SINCE;
    const page = await loadedPage();
    expect(page.olderTracesNote(SINCE)).toBe('');

    server.tracesSince = 0;
    await page.loadChats();
    expect(page.olderTracesNote(1)).toBe('');
  });

  it('are not mentioned by a Jarvis that does not say', async () => {
    const page = await openPage();
    expect(page.olderTracesNote(1)).toBe('');
  });
});

describe('all chats at once', () => {
  it('replaces them, or changes nothing if Jarvis refuses', async () => {
    const page = await loadedPage();
    const id = page.state.createConversation('m');
    page.state.addMessage(id, user('old'));
    await settle();
    const file = { version: 1 as const, activeId: 'n', conversations: {
      n: { id: 'n', title: 'N', model: 'm', createdAt: 1, updatedAt: 1, messages: [user('new')] },
    } };

    server.fault = (method) => (method === 'PUT' ? 503 : null);
    await expect(page.state.replaceConversations(file)).rejects.toThrow('refused');
    expect(shown(page)).toEqual(['old']);

    server.fault = () => null;
    await page.state.replaceConversations(file);
    expect(page.state.conversations.map((c) => c.id)).toEqual(['n']);
    expect(shown(page)).toEqual(['new']);
    expect(server.deleted.has(id)).toBe(true);
  });

  it('puts messages that are not saved yet in an export', async () => {
    const page = await loadedPage();
    const id = page.state.createConversation('m');
    page.state.addMessage(id, user('saved'));
    await settle();
    server.fault = (method) => (method === 'PUT' ? 503 : null);
    page.state.addMessage(id, reply('only here'));
    await settle();
    const all = await page.allChats();
    expect(all.conversations[id].messages.map((m) => m.content)).toEqual(['saved', 'only here']);
    expect(all.activeId).toBe(id);
  });
});

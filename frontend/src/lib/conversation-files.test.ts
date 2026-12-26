import { describe, expect, it, vi } from 'vitest';
import { emptyConversationStore, parseConversationFile } from './conversation-files';

const example = () => ({
  version: 1 as const,
  activeId: 'chat-1',
  conversations: {
    'chat-1': { id: 'chat-1', title: 'Example', model: 'test', createdAt: 1, updatedAt: 2,
      messages: [{ id: 'message-1', role: 'user' as const, content: 'Hello', timestamp: 1 }] },
  },
});

describe('chat files', () => {
  it('accepts complete and empty exports', () => {
    expect(parseConversationFile(JSON.stringify(example()))).toEqual(example());
    expect(parseConversationFile(JSON.stringify(emptyConversationStore()))).toEqual(emptyConversationStore());
  });
  it('rejects malformed JSON, wrong versions, mismatched IDs and invalid messages', () => {
    expect(() => parseConversationFile('{')).toThrow();
    expect(() => parseConversationFile('{"version":2}')).toThrow();
    const bad = example();
    bad.conversations['chat-1'].id = 'other';
    expect(() => parseConversationFile(JSON.stringify(bad))).toThrow();
    const invalid = { ...example(), activeId: 'missing' };
    expect(() => parseConversationFile(JSON.stringify(invalid))).toThrow();
    const messages = example();
    messages.conversations['chat-1'].messages.push(messages.conversations['chat-1'].messages[0]);
    expect(() => parseConversationFile(JSON.stringify(messages))).toThrow();
  });
  it('checks optional message details and dates before accepting a file', () => {
    for (const details of [{ researchSources: [null] }, { researchTraces: [{ status: 'complete' }] },
      { telemetry: { total_ms: 'slow' } }, { outcome: { kind: 'unknown' } }, { audio: {} }, { pictureCount: 'two' }, { pictureCount: 1.5 }, { documentNames: 'plan.docx' }, { documentNames: [1] },
      { timestamp: 1e30 }]) {
      const file = example();
      Object.assign(file.conversations['chat-1'].messages[0], details);
      expect(() => parseConversationFile(JSON.stringify(file))).toThrow();
    }
    const file = example();
    Object.assign(file.conversations['chat-1'].messages[0], {
      researchTraces: [{ id: 'r', query: 'topic', status: 'complete', timeRange: { start: 'today' }, topTitles: ['Title'] }],
      researchSources: [{ ref: 1, title: 'Title' }], outcome: { kind: 'unfinished' }, pictureCount: 2, documentNames: ['plan.docx'],
    });
    expect(parseConversationFile(JSON.stringify(file))).toEqual(file);
  });
});

describe('replacing all chats', () => {
  it('updates the open chat and waits for requests to settle', async () => {
    const values = new Map<string, string>();
    vi.stubGlobal('localStorage', { getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => { values.set(key, value); } });
    const { useAppStore } = await import('./store');
    const { beginChatRequest, abortChatRequest, endChatRequest } = await import('./chat-request');
    const request = beginChatRequest()!;
    abortChatRequest();
    const sent = vi.fn(async () => Response.json({ count: 1 }));
    vi.stubGlobal('fetch', sent);
    await expect(useAppStore.getState().replaceConversations(example())).rejects.toThrow('Wait for');
    expect(sent).not.toHaveBeenCalled();
    endChatRequest(request);
    await useAppStore.getState().replaceConversations(example());
    expect(useAppStore.getState().messages[0].content).toBe('Hello');
    await useAppStore.getState().replaceConversations(emptyConversationStore());
    expect(useAppStore.getState().messages).toEqual([]);
    expect(useAppStore.getState().activeId).toBeNull();
    vi.unstubAllGlobals();
  });
});

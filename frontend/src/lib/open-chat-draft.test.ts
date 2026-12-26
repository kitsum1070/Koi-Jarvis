import { expect, it, vi } from 'vitest';
import { draftKey, readDraft, takeSendRequest, writeDraft } from './chat-drafts';
import { readDraftPictures, writeDraftPictures } from './chat-pictures';
import { emptyConversationStore } from './conversation-files';
import { prepareChatDraft } from './open-chat-draft';
import { useAppStore } from './store';

it('keeps an existing draft when opening an example in a new chat', async () => {
  const values = new Map<string, string>();
  vi.stubGlobal('localStorage', { getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, value); } });
  try {
    vi.stubGlobal('fetch', async () => Response.json({ count: 0 }));
    await useAppStore.getState().replaceConversations(emptyConversationStore());
    writeDraft('', 'My unfinished question');
    prepareChatDraft('Help me plan my day');
    const second = useAppStore.getState().activeId!;
    const first = useAppStore.getState().conversations.find((chat) => chat.id !== second)!.id;
    expect(readDraft(draftKey(first))).toBe('My unfinished question');
    expect(second).not.toBe(first);
    expect(readDraft(draftKey(second))).toBe('Help me plan my day');
    expect(readDraft('')).toBe('');
  } finally {
    vi.unstubAllGlobals();
  }
});

it('leaves unsent pictures in their own chat', async () => {
  const values = new Map<string, string>();
  vi.stubGlobal('localStorage', { getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, value); } });
  try {
    vi.stubGlobal('fetch', async () => Response.json({ count: 0 }));
    await useAppStore.getState().replaceConversations(emptyConversationStore());
    writeDraft('', '');
    writeDraftPictures('', [{ id: 'a', data: 'x' }]);
    prepareChatDraft('What is due today?', { send: true });
    const second = useAppStore.getState().activeId!;
    const first = useAppStore.getState().conversations.find((chat) => chat.id !== second)!.id;
    expect(readDraftPictures(first)).toHaveLength(1);
    expect(readDraftPictures(second)).toEqual([]);
    expect(readDraftPictures('')).toEqual([]);
    takeSendRequest(draftKey(second));
  } finally {
    vi.unstubAllGlobals();
  }
});

it('asks for a draft to be sent only once, and only when told to', async () => {
  const values = new Map<string, string>();
  vi.stubGlobal('localStorage', { getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, value); } });
  try {
    vi.stubGlobal('fetch', async () => Response.json({ count: 0 }));
    await useAppStore.getState().replaceConversations(emptyConversationStore());
    writeDraft('', '');
    prepareChatDraft('An example to edit');
    expect(takeSendRequest(draftKey(useAppStore.getState().activeId))).toBe(false);
    prepareChatDraft('What is due today?', { send: true });
    const key = draftKey(useAppStore.getState().activeId);
    expect(readDraft(key)).toBe('What is due today?');
    expect(takeSendRequest('another chat')).toBe(false);
    expect(takeSendRequest(key)).toBe(true);
    expect(takeSendRequest(key)).toBe(false);
  } finally {
    vi.unstubAllGlobals();
  }
});

it('starts a new chat rather than writing into one that is not loaded', async () => {
  vi.stubGlobal('localStorage', { getItem: () => null, setItem: () => {} });
  try {
    useAppStore.setState({ activeId: 'not-loaded', messages: [], messagesStatus: 'loading' });
    prepareChatDraft('Help me plan my day');
    expect(useAppStore.getState().activeId).not.toBe('not-loaded');
    expect(readDraft(draftKey('not-loaded'))).toBe('');
  } finally {
    vi.unstubAllGlobals();
  }
});

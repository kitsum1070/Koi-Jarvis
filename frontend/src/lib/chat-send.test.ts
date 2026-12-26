import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { readDraft, writeDraft } from './chat-drafts';
import { readDraftDocuments, sentDocuments, writeDraftDocuments } from './chat-documents';
import { readDraftPictures, sentPictures, writeDraftPictures } from './chat-pictures';
import { saveUserMessage } from './chat-send';
import { emptyConversationStore } from './conversation-files';
import { useAppStore } from './store';

const pictures = [{ id: 'a', data: 'private-picture' }];
let values: Map<string, string>;

beforeEach(async () => {
  values = new Map();
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => {
      values.set(key, value);
    },
  });
  vi.stubGlobal('fetch', async () => Response.json({ count: 0 }));
  await useAppStore.getState().replaceConversations(emptyConversationStore());
});

afterEach(() => vi.unstubAllGlobals());

it('starts a chat with a picture alone, and saves only that there was one', async () => {
  const sent = vi.fn(async (_url: string, _init?: RequestInit) => Response.json({ messageCount: 1 }));
  vi.stubGlobal('fetch', sent);
  writeDraftPictures('', pictures);
  const saved = saveUserMessage('', 'm');

  expect(saved.sent).toBe(true);
  const [message] = useAppStore.getState().messages;
  expect(message).toMatchObject({ content: '', pictureCount: 1 });
  expect(sentPictures(message.id)).toEqual(pictures);
  expect(useAppStore.getState().conversations[0].title).toBe('Picture');
  await vi.waitFor(() => expect(sent).toHaveBeenCalled());
  expect(JSON.stringify(sent.mock.calls)).toContain('pictureCount');
  expect(JSON.stringify(sent.mock.calls)).not.toContain('private-picture');
  expect([...values.values()].join()).not.toContain('private-picture');
  expect(readDraftPictures('')).toEqual([]);
  expect(readDraftPictures(useAppStore.getState().activeId!)).toEqual([]);

  await useAppStore.getState().deleteConversation(useAppStore.getState().activeId!);
  expect(sentPictures(message.id)).toEqual([]);
});

it('sends a file with its name saved and its text kept on the page only', async () => {
  const sent = vi.fn(async (_url: string, _init?: RequestInit) => Response.json({ messageCount: 1 }));
  vi.stubGlobal('fetch', sent);
  const documents = [{ id: 'd', name: 'plan.docx', text: 'private-words' }];
  writeDraftDocuments('', documents);
  expect(saveUserMessage('', 'm').sent).toBe(true);

  const [message] = useAppStore.getState().messages;
  expect(message).toMatchObject({ content: '', documentNames: ['plan.docx'] });
  expect(message).not.toHaveProperty('pictureCount');
  expect(sentDocuments(message.id)).toEqual(documents);
  expect(useAppStore.getState().conversations[0].title).toBe('plan.docx');
  await vi.waitFor(() => expect(sent).toHaveBeenCalled());
  expect(JSON.stringify(sent.mock.calls)).toContain('plan.docx');
  expect(JSON.stringify(sent.mock.calls)).not.toContain('private-words');
  expect([...values.values()].join()).not.toContain('private-words');
  expect(readDraftDocuments('')).toEqual([]);
  expect(readDraftDocuments(useAppStore.getState().activeId!)).toEqual([]);

  await useAppStore.getState().deleteConversation(useAppStore.getState().activeId!);
  expect(sentDocuments(message.id)).toEqual([]);
});

it('keeps the text and the pictures in the box when the chat cannot take them', () => {
  for (const [messagesStatus, reason] of [['failed', 'not-loaded'], ['ready', 'deleted']] as const) {
    const id = 'not-here';
    useAppStore.setState({ activeId: id, messagesStatus });
    writeDraft(id, 'look');
    writeDraftPictures(id, pictures);

    expect(saveUserMessage('look', 'm')).toEqual({ sent: false, reason });
    expect(readDraft(id)).toBe('look');
    expect(readDraftPictures(id)).toEqual(pictures);
    writeDraft(id, '');
    writeDraftPictures(id, []);
  }
});

it('sends plain text as before', () => {
  saveUserMessage(' hello ', 'm');
  expect(useAppStore.getState().messages[0]).not.toHaveProperty('pictureCount');
  expect(useAppStore.getState().conversations[0].title).toBe('hello');
});

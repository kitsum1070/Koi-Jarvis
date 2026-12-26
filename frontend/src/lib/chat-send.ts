import { draftKey, writeDraft } from './chat-drafts';
import { keepSentDocuments, moveDraftDocuments, readDraftDocuments, writeDraftDocuments } from './chat-documents';
import { keepSentPictures, moveDraftPictures, readDraftPictures, writeDraftPictures } from './chat-pictures';
import { generateId, useAppStore } from './store';

export type SavedMessage = { sent: true; conversationId: string } | { sent: false; reason: 'not-loaded' | 'deleted' };

/**
 * Puts a message in its chat with the pictures and files added to it, starting a chat if
 * none is open. If the chat cannot take it, the draft stays in the box.
 */
export function saveUserMessage(draft: string, model: string): SavedMessage {
  const store = useAppStore.getState();
  let id = store.activeId;
  if (!id) {
    id = store.createConversation(model);
    writeDraft(draftKey(id), draft);
    writeDraft(draftKey(null), '');
    moveDraftPictures(draftKey(null), draftKey(id));
    moveDraftDocuments(draftKey(null), draftKey(id));
  }
  const messageId = generateId();
  const pictures = readDraftPictures(draftKey(id));
  // Before the message is shown, so it is shown with them.
  keepSentPictures(messageId, pictures);
  const documents = readDraftDocuments(draftKey(id));
  keepSentDocuments(messageId, documents);
  const saved = store.addMessage(id, {
    id: messageId,
    role: 'user',
    content: draft.trim(),
    timestamp: Date.now(),
    ...(pictures.length ? { pictureCount: pictures.length } : {}),
    ...(documents.length ? { documentNames: documents.map((document) => document.name) } : {}),
  });
  if (!saved) {
    keepSentPictures(messageId, []);
    keepSentDocuments(messageId, []);
    return { sent: false, reason: useAppStore.getState().messagesStatus === 'ready' ? 'deleted' : 'not-loaded' };
  }
  writeDraft(draftKey(id), '');
  writeDraftPictures(draftKey(id), []);
  writeDraftDocuments(draftKey(id), []);
  return { sent: true, conversationId: id };
}

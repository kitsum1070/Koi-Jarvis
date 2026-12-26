import { draftKey, readDraft, sendDraftWhenShown, writeDraft } from './chat-drafts';
import { moveDraftDocuments, readDraftDocuments } from './chat-documents';
import { moveDraftPictures, readDraftPictures } from './chat-pictures';
import { useAppStore } from './store';

function hasDraft(key: string): boolean {
  return !!readDraft(key) || readDraftPictures(key).length > 0 || readDraftDocuments(key).length > 0;
}

/** Open a fresh draft without replacing text, pictures or files the user already has; `send` sends it once Chat opens. */
export function prepareChatDraft(text: string, { send = false } = {}): void {
  const state = useAppStore.getState();
  let id = state.activeId;
  if (!id && hasDraft('')) {
    id = state.createConversation(state.selectedModel);
    writeDraft(draftKey(id), readDraft(''));
    writeDraft('', '');
    moveDraftPictures('', draftKey(id));
    moveDraftDocuments('', draftKey(id));
  }
  if (id && (state.messages.length > 0 || state.messagesStatus !== 'ready' || hasDraft(draftKey(id)))) {
    id = state.createConversation(state.selectedModel);
  }
  writeDraft(draftKey(id), text);
  if (send) sendDraftWhenShown(draftKey(id));
}

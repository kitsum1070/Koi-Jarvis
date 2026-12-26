import type { ChatMessage } from '../types';
import { attachmentStore, type AttachmentSupport } from './attachments';

/**
 * Files in Chat. Jarvis reads a file once, when it is attached, and the page
 * keeps the text while it is open. A saved message holds only the names.
 */
export interface AttachedDocument {
  id: string;
  name: string;
  text: string;
}

/** The most files in one message, and in one request with those sent earlier. The server has the same limit. */
export const DOCUMENTS_MAX = 4;

/** What the file picker offers: pictures, and the files Jarvis can read. */
export const ATTACHABLE = 'image/*,.pdf,.docx,.pptx,.txt,.md,.csv';

const PICTURE_NAME = /\.(?:png|jpe?g|gif|webp|bmp|avif|heic|heif|tiff?)$/i;

const store = attachmentStore<AttachedDocument>(DOCUMENTS_MAX);

export const readDraftDocuments = store.readDraft;
export const writeDraftDocuments = store.writeDraft;
export const moveDraftDocuments = store.moveDraft;
export const useDraftDocuments = store.useDraft;
export const sentDocuments = store.sentWith;
export const keepSentDocuments = store.keepSent;

/** Forgets the files of a deleted chat, sent and unsent. */
export function forgetDocuments(chatId: string, messages: ReadonlyArray<ChatMessage>): void {
  store.forget(chatId, messages.map((message) => message.id));
}

export type RequestDocument = Pick<AttachedDocument, 'name' | 'text'>;

/** The files a request takes along, by message; see `forRequest` in attachments. */
export function documentsForRequest(messages: ReadonlyArray<ChatMessage>, earlier: boolean): Map<string, RequestDocument[]> {
  const chosen = store.forRequest(messages.map((message) => message.id), earlier);
  return new Map([...chosen].map(([id, documents]) => [id, documents.map(({ name, text }) => ({ name, text }))]));
}

/** Whether a file goes in as a picture. Windows gives some photos, such as HEIC, no type. */
export function isPicture(file: Pick<File, 'name' | 'type'>): boolean {
  return file.type.startsWith('image/') || (!file.type && PICTURE_NAME.test(file.name));
}

/** Why the files in the box cannot be sent, or null. */
export function documentsRefused(deepResearch: boolean, support: AttachmentSupport): string | null {
  if (deepResearch) return 'Deep Research cannot read attached files.';
  return support.state === 'no' ? support.reason : null;
}

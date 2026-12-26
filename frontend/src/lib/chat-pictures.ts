import type { ChatMessage } from '../types';
import { attachmentStore, type AttachmentSupport } from './attachments';

/**
 * Pictures in Chat. They are kept only while the page is open; a saved
 * message holds just their number.
 */
export interface Picture {
  id: string;
  /** JPEG, base64. */
  data: string;
}

/** The most pictures in one message, and in one request with those sent earlier. The server has the same limit. */
export const PICTURES_MAX = 4;

/**
 * About 1,200 of the 16,384 tokens the local model can hold, so four pictures
 * still leave room for the chat.
 */
const PIXELS_MAX = 1_200_000;

/** Vision models cannot read anything narrower than one of their tiles. */
const SIDE_MIN = 32;

const store = attachmentStore<Picture>(PICTURES_MAX);

export function pictureUrl(picture: Picture): string {
  return `data:image/jpeg;base64,${picture.data}`;
}

export const readDraftPictures = store.readDraft;
export const writeDraftPictures = store.writeDraft;
export const moveDraftPictures = store.moveDraft;
export const useDraftPictures = store.useDraft;
export const sentPictures = store.sentWith;
export const keepSentPictures = store.keepSent;

/** Forgets the pictures of a deleted chat, sent and unsent. */
export function forgetPictures(chatId: string, messages: ReadonlyArray<ChatMessage>): void {
  store.forget(chatId, messages.map((message) => message.id));
}

/** The pictures a request takes along, by message; see `forRequest` in attachments. */
export function picturesForRequest(messages: ReadonlyArray<ChatMessage>, earlier: boolean): Map<string, string[]> {
  const chosen = store.forRequest(messages.map((message) => message.id), earlier);
  return new Map([...chosen].map(([id, pictures]) => [id, pictures.map((picture) => picture.data)]));
}

/** The size a picture is sent at: its own, or smaller with the same shape. */
export function pictureSize(width: number, height: number): { width: number; height: number } {
  const scale = Math.min(1, Math.sqrt(PIXELS_MAX / (width * height)));
  return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) };
}

/**
 * Reads a file as a picture. Drawing it again shrinks it, turns every format
 * the browser knows into JPEG and leaves out hidden details such as where a
 * photo was taken. Rejects if the file is not a picture.
 */
export async function readPicture(file: Blob): Promise<Picture> {
  const bitmap = await createImageBitmap(file);
  try {
    const { width, height } = pictureSize(bitmap.width, bitmap.height);
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(SIDE_MIN, width);
    canvas.height = Math.max(SIDE_MIN, height);
    const context = canvas.getContext('2d');
    if (!context) throw new Error('This browser cannot draw pictures.');
    // JPEG has no transparency; without this, see-through parts turn black.
    context.fillStyle = 'white';
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.imageSmoothingQuality = 'high';
    context.drawImage(bitmap, 0, 0, width, height);
    const url = canvas.toDataURL('image/jpeg', 0.92);
    return { id: crypto.randomUUID?.() ?? `${Date.now()}-${Math.random()}`, data: url.slice(url.indexOf(',') + 1) };
  } finally {
    bitmap.close();
  }
}

/**
 * The pictures and files in a paste, or null to let the browser paste as usual.
 * Word and Excel put a picture of copied text next to the text, and then the text
 * is meant.
 */
export function pastedFiles(clipboard: Pick<DataTransfer, 'files' | 'types'>): File[] | null {
  if (clipboard.types.includes('text/plain')) return null;
  const files = Array.from(clipboard.files);
  return files.length ? files : null;
}


/** Why the pictures in the box cannot be sent, or null. */
export function picturesRefused(deepResearch: boolean, support: AttachmentSupport): string | null {
  if (deepResearch) return 'Deep Research works with text only.';
  return support.state === 'no' ? support.reason : null;
}

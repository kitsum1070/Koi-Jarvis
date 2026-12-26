import { useCallback, useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { fetchDocumentSupport, fetchPictureSupport, readChatDocument } from '../lib/api';
import type { AttachmentSupport } from '../lib/attachments';
import { draftKey } from '../lib/chat-drafts';
import {
  DOCUMENTS_MAX,
  isPicture,
  readDraftDocuments,
  useDraftDocuments,
  writeDraftDocuments,
} from '../lib/chat-documents';
import {
  PICTURES_MAX,
  readDraftPictures,
  readPicture,
  useDraftPictures,
  writeDraftPictures,
} from '../lib/chat-pictures';

const CHECK_MS = 5000;

type SupportCheck = (model: string, signal?: AbortSignal) => Promise<{ accepted: boolean; reason: string | null }>;

/** Whether `model` may be sent pictures or files. Asked while `needed`, and again when `round` changes. */
function useSupport(check: SupportCheck, fallback: string, model: string, needed: boolean, round: unknown): AttachmentSupport {
  const [answer, setAnswer] = useState<{ model: string; support: AttachmentSupport } | null>(null);
  useEffect(() => {
    if (!needed || !model) return;
    let cancelled = false;
    check(model, AbortSignal.timeout(CHECK_MS))
      .then(({ accepted, reason }): AttachmentSupport =>
        accepted ? { state: 'yes' } : { state: 'no', reason: reason || fallback })
      .catch((): AttachmentSupport => ({ state: 'unknown' }))
      .then((support) => {
        if (!cancelled) setAnswer({ model, support });
      });
    return () => {
      cancelled = true;
    };
  }, [check, fallback, model, needed, round]);
  return answer?.model === model ? answer.support : { state: 'checking' };
}

function added(count: number, one: string, many: string): string {
  return count === 1 ? `${one} added.` : `${count} ${many} added.`;
}

/**
 * The unsent pictures and files of a chat: adding (also by dropping them on the
 * page), removing and whether they can go.
 */
export function useChatAttachments(options: {
  conversationId: string | null;
  model: string;
  /** The chat still has pictures or files, which a follow-up question takes along. */
  picturesSentBefore: boolean;
  documentsSentBefore: boolean;
  replying: boolean;
}) {
  const { conversationId, model, picturesSentBefore, documentsSentBefore, replying } = options;
  const key = draftKey(conversationId);
  const pictures = useDraftPictures(key);
  const documents = useDraftDocuments(key);
  const [addingPictures, setAddingPictures] = useState(0);
  const [readingFiles, setReadingFiles] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [announcement, setAnnouncement] = useState('');
  const pictureSupport = useSupport(
    fetchPictureSupport, 'This model cannot look at pictures.', model, pictures.length > 0 || picturesSentBefore, replying);
  const documentSupport = useSupport(
    fetchDocumentSupport, 'This model cannot be sent files.', model, documents.length > 0 || documentsSentBefore, replying);

  const addPictures = useCallback(async (files: File[]): Promise<number> => {
    let count = 0;
    for (const file of files) {
      if (readDraftPictures(key).length >= PICTURES_MAX) {
        toast.error(`A message can hold ${PICTURES_MAX} pictures.`);
        break;
      }
      try {
        const picture = await readPicture(file);
        const now = readDraftPictures(key);
        if (now.length < PICTURES_MAX) {
          writeDraftPictures(key, [...now, picture]);
          count += 1;
        }
      } catch {
        toast.error(`${file.name || 'This file'} could not be opened as a picture.`);
      }
    }
    return count;
  }, [key]);

  const addDocuments = useCallback(async (files: File[]): Promise<number> => {
    let count = 0;
    for (const file of files) {
      if (readDraftDocuments(key).length >= DOCUMENTS_MAX) {
        toast.error(`A message can hold ${DOCUMENTS_MAX} files.`);
        break;
      }
      try {
        const { name, text } = await readChatDocument(file);
        const now = readDraftDocuments(key);
        if (now.length < DOCUMENTS_MAX) {
          const id = crypto.randomUUID?.() ?? `${Date.now()}-${Math.random()}`;
          writeDraftDocuments(key, [...now, { id, name, text }]);
          count += 1;
        }
      } catch (error) {
        // The server says why it cannot read a file. Anything else means it did not answer.
        const reason = error instanceof Error && !(error instanceof TypeError) ? error.message : '';
        toast.error(reason || `${file.name || 'This file'} could not be read, because Jarvis did not answer.`, { duration: 8000 });
      }
    }
    return count;
  }, [key]);

  const add = useCallback(async (files: File[]) => {
    const pictureFiles = files.filter(isPicture);
    const otherFiles = files.filter((file) => !isPicture(file));
    setAnnouncement('');
    setAddingPictures((count) => count + pictureFiles.length);
    setReadingFiles((count) => count + otherFiles.length);
    const said: string[] = [];
    try {
      const [picturesAdded, filesAdded] = await Promise.all([addPictures(pictureFiles), addDocuments(otherFiles)]);
      if (picturesAdded) said.push(added(picturesAdded, 'Picture', 'pictures'));
      if (filesAdded) said.push(added(filesAdded, 'File', 'files'));
    } finally {
      setAddingPictures((count) => count - pictureFiles.length);
      setReadingFiles((count) => count - otherFiles.length);
      if (said.length) setAnnouncement(said.join(' '));
    }
  }, [addPictures, addDocuments]);

  const removePicture = useCallback((id: string) => {
    const left = readDraftPictures(key).filter((picture) => picture.id !== id);
    writeDraftPictures(key, left);
    setAnnouncement(`Picture removed. ${left.length} left.`);
  }, [key]);

  const removeDocument = useCallback((id: string) => {
    const now = readDraftDocuments(key);
    writeDraftDocuments(key, now.filter((document) => document.id !== id));
    setAnnouncement(`${now.find((document) => document.id === id)?.name ?? 'File'} removed.`);
  }, [key]);

  // Anywhere on the page: a file dropped beside the box would otherwise open
  // in place of the dashboard.
  const addRef = useRef(add);
  addRef.current = add;
  useEffect(() => {
    const hasFiles = (event: DragEvent) => !!event.dataTransfer?.types.includes('Files');
    const over = (event: DragEvent) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      event.dataTransfer!.dropEffect = 'copy';
      setDragging(true);
    };
    const leave = (event: DragEvent) => {
      if (!event.relatedTarget) setDragging(false);
    };
    const drop = (event: DragEvent) => {
      setDragging(false);
      if (!hasFiles(event)) return;
      event.preventDefault();
      void addRef.current(Array.from(event.dataTransfer!.files));
    };
    window.addEventListener('dragover', over);
    window.addEventListener('dragleave', leave);
    window.addEventListener('drop', drop);
    return () => {
      window.removeEventListener('dragover', over);
      window.removeEventListener('dragleave', leave);
      window.removeEventListener('drop', drop);
    };
  }, []);

  return {
    pictures,
    documents,
    addingPictures: addingPictures > 0,
    readingFiles: readingFiles > 0,
    dragging,
    announcement,
    pictureSupport,
    documentSupport,
    add,
    removePicture,
    removeDocument,
  };
}

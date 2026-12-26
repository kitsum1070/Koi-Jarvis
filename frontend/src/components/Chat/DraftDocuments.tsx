import { FileText, X } from 'lucide-react';
import type { AttachedDocument } from '../../lib/chat-documents';

/** The files waiting to be sent, above the text in the message box. */
export function DraftDocuments({ documents, reading, onRemove }: {
  documents: readonly AttachedDocument[];
  reading: boolean;
  onRemove: (id: string) => void;
}) {
  if (!documents.length && !reading) return null;
  return (
    <ul aria-label="Files to send" className="flex w-full flex-wrap gap-2 pt-1">
      {documents.map((document) => (
        <li
          key={document.id}
          className="flex h-11 max-w-full items-center rounded-lg pl-3 text-sm"
          style={{ border: '1px solid var(--color-border)', color: 'var(--color-text)' }}
        >
          <FileText size={16} aria-hidden="true" className="shrink-0" />
          <span className="ml-2 min-w-0 truncate" title={document.name}>{document.name}</span>
          <button
            type="button"
            onClick={() => onRemove(document.id)}
            aria-label={`Remove ${document.name}`}
            title="Remove"
            className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg cursor-pointer hover:bg-[var(--color-bg-tertiary)]"
          >
            <X size={14} aria-hidden="true" />
          </button>
        </li>
      ))}
      {reading && (
        <li
          className="flex h-11 items-center rounded-lg px-3 text-xs"
          style={{
            border: '1px dashed var(--color-border)',
            // A touch stronger than the secondary text colour, for 4.5:1 at this size in both themes.
            color: 'color-mix(in srgb, var(--color-text-secondary) 80%, var(--color-text))',
          }}
        >
          Reading the file…
        </li>
      )}
    </ul>
  );
}

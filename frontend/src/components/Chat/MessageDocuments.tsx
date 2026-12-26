import { FileText } from 'lucide-react';
import { sentDocuments } from '../../lib/chat-documents';
import type { ChatMessage } from '../../types';

/** The files sent with a message, or a line in their place once their text is gone. */
export function MessageDocuments({ message }: { message: ChatMessage }) {
  const names = message.documentNames ?? [];
  if (!names.length) return null;

  if (!sentDocuments(message.id).length) {
    return (
      <p className="mb-1 max-w-[85%] text-right text-xs italic" style={{ color: 'var(--color-text-secondary)' }}>
        {names.join(', ')} {names.length === 1 ? 'was' : 'were'} attached here.
        Chat keeps files only while its page is open.
      </p>
    );
  }
  return (
    <ul aria-label="Attached files" className="mb-1 flex max-w-[85%] flex-wrap justify-end gap-2">
      {names.map((name, index) => (
        <li
          key={index}
          className="flex max-w-full items-center rounded-lg px-3 py-2 text-sm"
          style={{ border: '1px solid var(--color-border)', color: 'var(--color-text)' }}
        >
          <FileText size={16} aria-hidden="true" className="shrink-0" />
          <span className="ml-2 min-w-0 truncate" title={name}>{name}</span>
        </li>
      ))}
    </ul>
  );
}

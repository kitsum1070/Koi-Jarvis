import { X } from 'lucide-react';
import { pictureUrl, type Picture } from '../../lib/chat-pictures';

/** The pictures waiting to be sent, above the text in the message box. */
export function DraftPictures({ pictures, adding, onRemove }: {
  pictures: readonly Picture[];
  adding: boolean;
  onRemove: (id: string) => void;
}) {
  if (!pictures.length && !adding) return null;
  return (
    <ul aria-label="Pictures to send" className="flex w-full flex-wrap gap-2 pt-1">
      {pictures.map((picture, index) => (
        <li key={picture.id} className="relative">
          <img
            src={pictureUrl(picture)}
            alt={`Picture ${index + 1}`}
            draggable={false}
            className="h-16 w-16 rounded-lg object-cover"
            style={{ border: '1px solid var(--color-border)' }}
          />
          <button
            type="button"
            onClick={() => onRemove(picture.id)}
            aria-label={`Remove picture ${index + 1}`}
            title="Remove"
            className="absolute -right-2 -top-2 flex h-6 w-6 items-center justify-center rounded-full cursor-pointer"
            style={{ background: 'var(--color-text)', color: 'var(--color-bg)' }}
          >
            <X size={14} />
          </button>
        </li>
      ))}
      {adding && (
        <li
          className="flex h-16 w-16 items-center justify-center rounded-lg text-[11px]"
          style={{ border: '1px dashed var(--color-border)', color: 'var(--color-text-secondary)' }}
        >
          Adding…
        </li>
      )}
    </ul>
  );
}

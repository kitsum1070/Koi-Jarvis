import { useState } from 'react';
import { pictureUrl, sentPictures } from '../../lib/chat-pictures';
import type { ChatMessage } from '../../types';
import { Dialog, DialogContent, DialogTitle } from '../ui/dialog';

/** The pictures sent with a message, or a line in their place once they are gone. */
export function MessagePictures({ message }: { message: ChatMessage }) {
  const [open, setOpen] = useState<number | null>(null);
  const count = message.pictureCount ?? 0;
  if (!count) return null;

  const pictures = sentPictures(message.id);
  if (!pictures.length) {
    return (
      <p className="mb-1 text-xs italic" style={{ color: 'var(--color-text-secondary)' }}>
        {count === 1 ? 'A picture was sent here. ' : `${count} pictures were sent here. `}
        Chat keeps pictures only while its page is open.
      </p>
    );
  }
  const shown = open === null ? undefined : pictures[open];
  return (
    <div className="mb-1 flex max-w-[85%] flex-wrap justify-end gap-2">
      {pictures.map((picture, index) => (
        <button
          key={picture.id}
          type="button"
          onClick={() => setOpen(index)}
          aria-label={`Enlarge picture ${index + 1}`}
          title="Enlarge"
          className="cursor-zoom-in"
        >
          <img
            src={pictureUrl(picture)}
            alt=""
            draggable={false}
            className={`${pictures.length > 1 ? 'max-h-36' : 'max-h-60'} max-w-full rounded-xl`}
            style={{ border: '1px solid var(--color-border)' }}
          />
        </button>
      ))}
      <Dialog open={!!shown} onOpenChange={(next) => { if (!next) setOpen(null); }}>
        <DialogContent
          className="w-max min-w-48 sm:max-w-[calc(100%-2rem)]"
          style={{ background: 'var(--color-surface)', color: 'var(--color-text)' }}
        >
          <DialogTitle>Picture {(open ?? 0) + 1}</DialogTitle>
          {shown && <img src={pictureUrl(shown)} alt={`Picture ${(open ?? 0) + 1}`} className="max-h-[80vh] max-w-full object-contain" />}
        </DialogContent>
      </Dialog>
    </div>
  );
}

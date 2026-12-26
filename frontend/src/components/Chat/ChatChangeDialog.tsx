import { useEffect, useState } from 'react';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../ui/dialog';

export function ChatChangeDialog({ title, description, confirmLabel, onCancel, onConfirm, children }: {
  title: string;
  description: string;
  confirmLabel: string;
  onCancel: () => void;
  onConfirm: () => void;
  children?: React.ReactNode;
}) {
  // Read while rendering, because Cancel takes the focus as soon as it is shown.
  const [opener] = useState(() => typeof document === 'undefined' ? null : document.activeElement);
  useEffect(() => () => {
    if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
  }, [opener]);
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onCancel(); }}>
      <DialogContent>
        <DialogHeader className="min-w-0">
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription className="min-w-0 [overflow-wrap:anywhere]">{description}</DialogDescription>
        </DialogHeader>
        {children}
        <DialogFooter>
          <button type="button" autoFocus onClick={onCancel} className="px-3 py-2 rounded-lg border border-[var(--color-border)] cursor-pointer">Cancel</button>
          <button type="button" onClick={onConfirm} className="px-3 py-2 rounded-lg cursor-pointer" style={{ background: 'var(--color-error)', color: 'var(--color-bg)' }}>{confirmLabel}</button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

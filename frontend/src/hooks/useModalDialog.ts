import { useEffect, useRef, type RefObject } from 'react';

const FOCUSABLE = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(',');

/**
 * Where Tab should send focus to keep it inside a modal, or null to let the
 * browser move it. `focusInPanel` is false when focus has fallen back to the
 * page body, for example after a click on the backdrop.
 */
export function tabTrapTarget<T>(
  items: readonly T[],
  active: T | null,
  panel: T,
  shiftKey: boolean,
  focusInPanel: boolean,
): T | null {
  if (items.length === 0) return panel;
  const first = items[0];
  const last = items[items.length - 1];
  if (!focusInPanel) return shiftKey ? last : first;
  if (shiftKey && (active === first || active === panel)) return last;
  if (!shiftKey && active === last) return first;
  return null;
}

/**
 * Modal behaviour for a panel with role="dialog": focus moves into it on
 * open (and again when `contentKey` changes), Tab and Shift+Tab stay inside,
 * Escape calls `onClose`, and focus returns to the opener on close.
 * The panel needs tabIndex={-1}.
 */
export function useModalDialog(
  panelRef: RefObject<HTMLElement | null>,
  onClose: () => void,
  contentKey?: unknown,
): void {
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  });

  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    return () => {
      if (opener?.isConnected) opener.focus();
    };
  }, []);

  useEffect(() => {
    const panel = panelRef.current;
    if (panel && !panel.contains(document.activeElement)) panel.focus();
  }, [panelRef, contentKey]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const panel = panelRef.current;
      if (!panel || event.defaultPrevented) return;
      const active = document.activeElement;
      const focusInPanel = !!active && panel.contains(active);
      // Leave keys alone when focus sits in another layer on top, such as
      // the command palette or a toast.
      const focusOnPage = !active || active === document.body || active === document.documentElement;
      if (!focusInPanel && !focusOnPage) return;

      if (event.key === 'Escape') {
        event.preventDefault();
        onCloseRef.current();
        return;
      }
      if (event.key !== 'Tab') return;
      const items = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
        (el) => el.getClientRects().length > 0,
      );
      const target = tabTrapTarget<HTMLElement>(items, active as HTMLElement | null, panel, event.shiftKey, focusInPanel);
      if (target) {
        event.preventDefault();
        target.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [panelRef]);
}

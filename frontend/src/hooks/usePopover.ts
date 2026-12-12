import { useEffect, type RefObject } from 'react';

/**
 * Closing rules for a small panel that opens under a button (a menu, the
 * approvals list): a click outside closes it, Escape closes it and hands the
 * keyboard back to the button, and tabbing out of it closes it.
 */
export function usePopover(
  containerRef: RefObject<HTMLElement | null>,
  triggerRef: RefObject<HTMLElement | null>,
  open: boolean,
  close: () => void,
): void {
  useEffect(() => {
    if (!open) return;
    const container = containerRef.current;
    const onMouseDown = (event: MouseEvent) => {
      if (container && !container.contains(event.target as Node)) close();
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      if (!container?.contains(document.activeElement)) return;
      event.preventDefault();
      close();
      triggerRef.current?.focus();
    };
    const onFocusOut = (event: FocusEvent) => {
      const next = event.relatedTarget as Node | null;
      // relatedTarget is null when focus leaves the window; keep it open then.
      if (next && container && !container.contains(next)) close();
    };
    document.addEventListener('mousedown', onMouseDown);
    document.addEventListener('keydown', onKeyDown);
    container?.addEventListener('focusout', onFocusOut);
    return () => {
      document.removeEventListener('mousedown', onMouseDown);
      document.removeEventListener('keydown', onKeyDown);
      container?.removeEventListener('focusout', onFocusOut);
    };
  }, [containerRef, triggerRef, open, close]);
}

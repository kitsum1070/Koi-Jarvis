/**
 * Moving the keyboard around a page: the start of the page, its search box,
 * the items of a long list, arrow keys inside lists and tab rows.
 *
 * Pages opt in with data attributes, so a page needs no code of its own:
 * - `data-page-focus` on the control that should get the keyboard when the
 *   page opens (the chat message box). Without one, the page's h1 gets it.
 * - `data-page-search` on the page's search box, for the "/" key.
 * - `data-kbd-item` on each item of the page's main list, for J and K.
 */

/** Id of the page's main region, rendered by Layout. */
export const MAIN_ID = 'main';

export const PAGE_FOCUS_ATTR = 'data-page-focus';
export const PAGE_SEARCH_ATTR = 'data-page-search';
export const LIST_ITEM_ATTR = 'data-kbd-item';
export const CHAT_SEARCH_ATTR = 'data-chat-search';

export function mainRegion(doc: Document = document): HTMLElement | null {
  return doc.getElementById(MAIN_ID);
}

function isShown(el: Element): boolean {
  return el.getClientRects().length > 0;
}

function isTextField(el: Element): el is HTMLInputElement | HTMLTextAreaElement {
  return el.tagName === 'TEXTAREA' || (el.tagName === 'INPUT' && (el as HTMLInputElement).type !== 'checkbox');
}

/** Focuses an element that may not be focusable yet, such as a heading. */
function focusElement(el: HTMLElement, { caretToEnd = false } = {}): void {
  if (el.tabIndex < 0 && !el.hasAttribute('tabindex')) el.setAttribute('tabindex', '-1');
  el.focus();
  if (caretToEnd && isTextField(el)) {
    const end = el.value.length;
    try {
      el.setSelectionRange(end, end);
    } catch {
      // Some input types (email, number) do not support selection.
    }
  }
}

/**
 * Puts the keyboard at the start of the page: its `data-page-focus` control,
 * else its first h1, else the main region itself.
 */
export function focusPageStart(main: HTMLElement | null): boolean {
  if (!main) return false;
  const marked = Array.from(main.querySelectorAll<HTMLElement>(`[${PAGE_FOCUS_ATTR}]`)).find(isShown);
  const heading = Array.from(main.querySelectorAll<HTMLElement>('h1')).find(isShown);
  focusElement(marked ?? heading ?? main, { caretToEnd: true });
  return true;
}

/** Focuses and selects the page's own search box. False when it has none. */
export function focusPageSearch(main: HTMLElement | null): boolean {
  const box = main
    ? Array.from(main.querySelectorAll<HTMLInputElement>(`[${PAGE_SEARCH_ATTR}]`)).find(isShown)
    : undefined;
  if (!box) return false;
  box.focus();
  box.select?.();
  return true;
}

/** Focuses the sidebar's chat search. False when it is not on screen. */
export function focusChatSearch(doc: Document): boolean {
  const box = Array.from(doc.querySelectorAll<HTMLInputElement>(`[${CHAT_SEARCH_ATTR}]`)).find(
    (el) => isShown(el) && !el.closest('[inert]'),
  );
  if (!box) return false;
  box.focus();
  box.select();
  return true;
}

/**
 * Index of the item J or K should move to. `current` is the item holding the
 * keyboard (-1 for none); with none, the first item still on screen is used
 * so a scrolled list does not jump back to the top.
 */
export function listStepIndex(count: number, current: number, step: 1 | -1, firstOnScreen: number): number {
  if (count === 0) return -1;
  if (current < 0) return Math.max(0, firstOnScreen);
  return Math.min(count - 1, Math.max(0, current + step));
}

/** Moves the keyboard to the next or previous `data-kbd-item` in the page. */
export function moveListItem(main: HTMLElement | null, step: 1 | -1, active: Element | null): boolean {
  if (!main) return false;
  const items = Array.from(main.querySelectorAll<HTMLElement>(`[${LIST_ITEM_ATTR}]`)).filter(isShown);
  if (items.length === 0) return false;
  const current = active ? items.findIndex((item) => item === active || item.contains(active)) : -1;
  const firstOnScreen = items.findIndex((item) => item.getBoundingClientRect().bottom > 0);
  const next = items[listStepIndex(items.length, current, step, firstOnScreen)];
  focusElement(next);
  next.scrollIntoView({ block: 'nearest' });
  return true;
}

/**
 * Index an arrow key moves to in a vertical list or a row of tabs, or null
 * for keys that do not move. Lists stop at their ends; tab rows wrap.
 */
export function arrowStepIndex(
  key: string,
  current: number,
  count: number,
  orientation: 'vertical' | 'horizontal',
): number | null {
  if (count === 0) return null;
  const forward = orientation === 'vertical' ? 'ArrowDown' : 'ArrowRight';
  const back = orientation === 'vertical' ? 'ArrowUp' : 'ArrowLeft';
  const wrap = orientation === 'horizontal';
  if (key === 'Home') return 0;
  if (key === 'End') return count - 1;
  if (key === forward) {
    if (current < 0) return 0;
    return current + 1 < count ? current + 1 : wrap ? 0 : current;
  }
  if (key === back) {
    if (current < 0) return count - 1;
    return current > 0 ? current - 1 : wrap ? count - 1 : current;
  }
  return null;
}

interface KeyEventLike {
  key: string;
  altKey: boolean;
  ctrlKey: boolean;
  metaKey: boolean;
  shiftKey: boolean;
  currentTarget: EventTarget & Element;
  preventDefault(): void;
}

/**
 * onKeyDown for a list container: Up, Down, Home and End move the keyboard
 * between the items matching `selector`. Tab still leaves the list.
 */
export function handleListArrows(event: KeyEventLike, selector: string): void {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const items = Array.from(event.currentTarget.querySelectorAll<HTMLElement>(selector)).filter(isShown);
  const active = event.currentTarget.ownerDocument.activeElement;
  const current = items.findIndex((item) => item === active);
  if (current < 0) return;
  const next = arrowStepIndex(event.key, current, items.length, 'vertical');
  if (next === null) return;
  event.preventDefault();
  items[next].focus();
}

/**
 * onKeyDown for a role="tablist": Left, Right, Home and End move to another
 * tab and open it, as the ARIA tabs pattern describes.
 */
export function handleTabListKeys(event: KeyEventLike): void {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const tabs = Array.from(event.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]')).filter(
    (tab) => isShown(tab) && !tab.hasAttribute('disabled'),
  );
  const active = event.currentTarget.ownerDocument.activeElement;
  const current = tabs.findIndex((tab) => tab === active);
  if (current < 0) return;
  const next = arrowStepIndex(event.key, current, tabs.length, 'horizontal');
  if (next === null) return;
  event.preventDefault();
  tabs[next].focus();
  tabs[next].click();
}

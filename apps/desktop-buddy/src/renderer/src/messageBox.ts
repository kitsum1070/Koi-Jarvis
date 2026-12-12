/**
 * Rules for her message box. It always takes typing, also while a reply is on
 * its way; only sending waits until the reply is in.
 */

/** The message to send, or null when the box is empty or a reply is still on its way (the draft then stays in the box). */
export function messageToSend(text: string, busy: boolean): string | null {
  const message = text.trim();
  return message && !busy ? message : null;
}

/** Read out when a message is sent; the reply itself is read from the bubble. */
export const WORKING_TEXT = 'Working on your message.';
/** Read out when Enter cannot send yet; the draft stays in the box. */
export const HELD_TEXT = "Not sent. I'm still on your last message.";

/** What to read out when Enter does not send: the held notice while busy, nothing for an empty box. */
export function heldAnnouncement(text: string, busy: boolean): string | null {
  return busy && text.trim() ? HELD_TEXT : null;
}

/**
 * Where the keyboard goes when the settings panel closes: back to the gear if
 * that opened it, otherwise to the message box. Nothing moves when the panel
 * closed because the user clicked another window, or when a control on the
 * page still holds the keyboard.
 */
export function focusAfterSettings(state: {
  openedFromGear: boolean;
  windowFocused: boolean;
  active: unknown;
  body: unknown;
}): 'gear' | 'box' | null {
  if (!state.windowFocused || !shouldReclaimFocus(state.active, state.body, null)) return null;
  return state.openedFromGear ? 'gear' : 'box';
}

interface Container {
  contains(other: unknown): boolean;
}

/**
 * Whether to put the keyboard back in the message box once a reply is in or
 * Jarvis has started: only when nothing on the page holds it, or a button in
 * the bubble does (it disappears with the old bubble). A settings field the
 * user moved to keeps it. Another app keeps it too, because the page's focused
 * element does not change when the window loses the focus.
 */
export function shouldReclaimFocus(
  active: unknown,
  body: unknown,
  bubble: Container | null,
): boolean {
  if (!active || active === body) return true;
  return bubble?.contains(active) ?? false;
}

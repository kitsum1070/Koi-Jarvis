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

const STOPPED_HERE = 'You stopped me here.';
const BACK_IN_BOX = 'Your message is back in the box.';
const KEPT = 'You were typing something new, so your message is kept here.';
const MAY_HAVE_ACTED = 'Jarvis may already have acted on it, so check before you send it again.';
const MAY_HAVE_ACTED_IN_PART = 'Jarvis may already have done part of it.';

/** What becomes of a message that could not be sent or got no reply. */
export interface FailedSend {
  /** What the box holds now. */
  text: string;
  /** Messages kept out of the box because something else was typed there meanwhile. */
  unsent: string | null;
  /** Said under the error in the bubble. */
  note: string | undefined;
}

/**
 * A message that failed goes back into the box, unless something else was typed there
 * meanwhile. That stays as it is, and the message is kept for the button in the bubble
 * (see putBack). Nothing is ever sent again without the user.
 */
export function afterFailedSend(state: {
  message: string;
  draft: string;
  unsent: string | null;
  mayHaveActed: boolean;
}): FailedSend {
  const { message, draft, unsent, mayHaveActed } = state;
  const boxIsFree = draft.trim() === '';
  const notes = [boxIsFree ? BACK_IN_BOX : KEPT, ...(mayHaveActed ? [MAY_HAVE_ACTED] : [])];
  return {
    text: boxIsFree ? message : draft,
    unsent: boxIsFree ? unsent : unsent === null ? message : `${unsent}\n${message}`,
    note: notes.join(' '),
  };
}

/**
 * What becomes of a message whose reply the user stopped. It goes back into an empty box, to
 * be changed and sent again. What was typed there meanwhile stays, and the message is dropped:
 * unlike a failed one, it was given up on purpose.
 */
export function afterStop(state: {
  message: string;
  draft: string;
  mayHaveActed: boolean;
  /** Part of the reply had been written, and still shows. */
  partly: boolean;
}): {
  text: string;
  restored: boolean;
  note: string | undefined;
} {
  const restored = state.draft.trim() === '';
  const notes = [
    ...(state.partly ? [STOPPED_HERE] : []),
    ...(restored ? [BACK_IN_BOX] : []),
    ...(state.mayHaveActed ? [MAY_HAVE_ACTED_IN_PART] : []),
  ];
  return {
    text: restored ? state.message : state.draft,
    restored,
    note: notes.join(' ') || undefined,
  };
}

/** The box once a kept message is put back: on lines of its own, above what is typed there. */
export function putBack(unsent: string, draft: string): string {
  return draft.trim() ? `${unsent}\n${draft}` : unsent;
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

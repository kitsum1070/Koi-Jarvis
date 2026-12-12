/**
 * Rules for the chat message box. Typing is never blocked: while a reply is
 * on its way or a model is loading, the box keeps taking text and only
 * sending waits.
 */

export type SendBlock = 'empty' | 'replying' | 'model-loading' | 'no-model';

export interface SendState {
  text: string;
  /** A reply is on its way, in this chat or another one, or is still finishing after Stop. */
  replying: boolean;
  modelLoading: boolean;
  selectedModel: string;
}

/** Why the message cannot be sent yet, or null when it can. */
export function sendBlock({ text, replying, modelLoading, selectedModel }: SendState): SendBlock | null {
  if (!text.trim()) return 'empty';
  if (replying) return 'replying';
  if (modelLoading) return 'model-loading';
  if (!selectedModel) return 'no-model';
  return null;
}

export interface HintState {
  replyingHere: boolean;
  replyingElsewhere: boolean;
  /** A stopped reply is still saving what it had. */
  stopping: boolean;
  modelLoading: boolean;
}

/** The line under the box while sending has to wait, or null for the usual key hints. */
export function inputHint({ replyingHere, replyingElsewhere, stopping, modelLoading }: HintState): string | null {
  if (replyingHere) return 'Still replying.';
  if (replyingElsewhere) return 'Replying in another chat.';
  if (stopping) return 'Stopping the reply.';
  if (modelLoading) return 'Loading the model.';
  return null;
}

/** What a screen reader hears, once, when Enter or Send could not send yet. */
export function heldNotice(hint: string | null): string {
  return `Not sent. ${hint ?? 'Wait for the reply to finish.'}`;
}

/** The parts of a key press in the box that decide what it does. */
export interface InputKey {
  key: string;
  shiftKey: boolean;
  isComposing: boolean;
  /** 229 marks a key an input method is still processing in some browsers. */
  keyCode: number;
}

/**
 * What a key press in the box does besides typing: Enter sends (Shift+Enter
 * starts a new line) and Escape hands the keyboard back to the page, so the
 * single-key page shortcuts work straight after typing. Nothing else in the box
 * uses Escape. While an input method is composing, Enter and Escape belong to
 * it: Enter picks the candidate and Escape closes the candidate list.
 */
export function inputKeyAction(event: InputKey): 'send' | 'leave' | null {
  if (event.isComposing || event.keyCode === 229) return null;
  if (event.key === 'Enter' && !event.shiftKey) return 'send';
  if (event.key === 'Escape') return 'leave';
  return null;
}

/**
 * Whether a finished reply may come with the morning digest's audio. Only the
 * digest agent collects a digest, so other replies skip the check instead of
 * asking for a digest that is not there.
 */
export function repliedWithDigest(toolCalls: ReadonlyArray<{ tool: string }>): boolean {
  return toolCalls.some((call) => call.tool === 'digest_collect');
}

interface FocusTarget {
  focus(): void;
}

interface DocumentLike {
  activeElement: unknown;
  body: unknown;
}

/** True when no control holds the keyboard, so typed keys would go to the page. */
export function focusIsNowhere(doc: DocumentLike): boolean {
  return !doc.activeElement || doc.activeElement === doc.body;
}

/**
 * A ref callback for a button that can vanish while it has the keyboard, such
 * as Stop when a reply finishes on its own. The keyboard then goes to `box()`
 * instead of falling to the page, where typed letters would set off the page
 * shortcuts. React detaches the ref while the button is still on the page.
 */
export function handFocusOnRemoval(box: () => FocusTarget | null) {
  return (node: { ownerDocument: DocumentLike } | null) => {
    if (!node) return;
    return () => {
      if (node.ownerDocument.activeElement === node) box()?.focus();
    };
  };
}

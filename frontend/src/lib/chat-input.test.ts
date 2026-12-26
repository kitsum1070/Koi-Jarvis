import { describe, expect, it, vi } from 'vitest';
import {
  attachmentsHeldBy,
  focusIsNowhere,
  handFocusOnRemoval,
  heldNotice,
  inputHint,
  inputKeyAction,
  repliedWithDigest,
  sendBlock,
} from './chat-input';

const ready = { text: 'hello', replying: false, modelLoading: false, selectedModel: 'qwen3:8b' };

describe('sendBlock', () => {
  it('sends a typed message when nothing is in the way', () => {
    expect(sendBlock(ready)).toBeNull();
  });

  it('holds the message while a reply is on its way', () => {
    expect(sendBlock({ ...ready, replying: true })).toBe('replying');
  });

  it('holds the message while a model is loading', () => {
    expect(sendBlock({ ...ready, modelLoading: true })).toBe('model-loading');
  });

  it('needs some text and a model', () => {
    expect(sendBlock({ ...ready, text: '  \n ' })).toBe('empty');
    expect(sendBlock({ ...ready, selectedModel: '' })).toBe('no-model');
  });

  it('reports an empty box before a running reply, so Enter on nothing stays quiet', () => {
    expect(sendBlock({ ...ready, text: '', replying: true })).toBe('empty');
  });

  it('sends pictures without any text, unless they have to wait or cannot go', () => {
    expect(sendBlock({ ...ready, text: '', attachments: 1 })).toBeNull();
    expect(sendBlock({ ...ready, text: '', attachments: 1, replying: true })).toBe('replying');
    expect(sendBlock({ ...ready, attachments: 1, attachmentsHeld: 'Checking the model.' })).toBe('attachments');
    // The first picture is still being read, so there is none yet.
    expect(sendBlock({ ...ready, text: '', attachmentsHeld: 'Adding the picture.' })).toBe('attachments');
  });

  it('holds a message for pictures or files in the box, and lets a follow-up go without refused ones', () => {
    const kind = { waiting: true, sentBefore: false, refused: null, checking: false };
    expect(attachmentsHeldBy(kind)).toBeNull();
    expect(attachmentsHeldBy({ ...kind, checking: true })).toBe('Checking the model.');
    expect(attachmentsHeldBy({ ...kind, refused: 'It runs in the cloud.', checking: true })).toBe('It runs in the cloud.');
    expect(attachmentsHeldBy({ ...kind, waiting: false, sentBefore: true, checking: true })).toBe('Checking the model.');
    expect(attachmentsHeldBy({ ...kind, waiting: false, sentBefore: true, refused: 'No.' })).toBeNull();
    expect(attachmentsHeldBy({ ...kind, waiting: false, checking: true })).toBeNull();
  });
});

describe('inputHint', () => {
  const idle = { replyingHere: false, replyingElsewhere: false, stopping: false, modelLoading: false };

  it('shows the usual key hints when sending is possible', () => {
    expect(inputHint(idle)).toBeNull();
  });

  it('says when sending will work again', () => {
    expect(inputHint({ ...idle, replyingHere: true })).toBe('Still replying.');
    expect(inputHint({ ...idle, modelLoading: true })).toBe('Loading the model.');
  });

  it('points to the other chat, where Stop is', () => {
    expect(inputHint({ ...idle, replyingElsewhere: true })).toBe(
      'Replying in another chat.',
    );
  });

  it('says a stopped reply is still finishing', () => {
    expect(inputHint({ ...idle, stopping: true })).toBe('Stopping the reply.');
  });

  it('builds the held-send announcement from the hint', () => {
    expect(heldNotice('Stopping the reply.')).toBe('Not sent. Stopping the reply.');
    expect(heldNotice(null)).toMatch(/^Not sent\. /);
  });
});

describe('inputKeyAction', () => {
  const key = (k: string, extra: Partial<Parameters<typeof inputKeyAction>[0]> = {}) =>
    inputKeyAction({ key: k, shiftKey: false, isComposing: false, keyCode: 0, ...extra });

  it('sends on Enter and leaves Shift+Enter for a new line', () => {
    expect(key('Enter')).toBe('send');
    expect(key('Enter', { shiftKey: true })).toBeNull();
  });

  it('leaves Enter to an input method that is still composing', () => {
    expect(key('Enter', { isComposing: true })).toBeNull();
    expect(key('Enter', { keyCode: 229 })).toBeNull();
  });

  it('leaves the box on Escape so page shortcuts work straight after typing', () => {
    expect(key('Escape')).toBe('leave');
    expect(key('Escape', { shiftKey: true })).toBe('leave');
  });

  it('leaves Escape to an input method that is still composing', () => {
    expect(key('Escape', { isComposing: true })).toBeNull();
    expect(key('Escape', { keyCode: 229 })).toBeNull();
  });

  it('treats letters as typing', () => {
    expect(key('h')).toBeNull();
    expect(key('c')).toBeNull();
  });
});

describe('repliedWithDigest', () => {
  it('checks for digest audio only after the digest agent ran', () => {
    expect(repliedWithDigest([{ tool: 'digest_collect' }, { tool: 'text_to_speech' }])).toBe(true);
    expect(repliedWithDigest([{ tool: 'web_search' }])).toBe(false);
    expect(repliedWithDigest([])).toBe(false);
  });
});

describe('focus helpers', () => {
  const body = { name: 'body' };

  it('sees the keyboard as nowhere when the page body or nothing holds it', () => {
    expect(focusIsNowhere({ activeElement: body, body })).toBe(true);
    expect(focusIsNowhere({ activeElement: null, body })).toBe(true);
    expect(focusIsNowhere({ activeElement: { name: 'sidebar link' }, body })).toBe(false);
  });

  it('hands the keyboard to the box when a focused Stop button is removed', () => {
    const doc = { activeElement: null as unknown, body };
    const stop = { ownerDocument: doc };
    const box = { focus: vi.fn() };
    const cleanup = handFocusOnRemoval(() => box)(stop);

    doc.activeElement = stop;
    cleanup?.();
    expect(box.focus).toHaveBeenCalledTimes(1);
  });

  it('leaves the keyboard alone when Stop did not have it', () => {
    const doc = { activeElement: body as unknown, body };
    const stop = { ownerDocument: doc };
    const box = { focus: vi.fn() };

    handFocusOnRemoval(() => box)(stop)?.();
    doc.activeElement = { name: 'sidebar link' };
    handFocusOnRemoval(() => box)(stop)?.();
    expect(box.focus).not.toHaveBeenCalled();
  });

  it('does nothing when the ref is cleared', () => {
    expect(handFocusOnRemoval(() => null)(null)).toBeUndefined();
  });
});

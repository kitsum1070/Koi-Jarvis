import { describe, expect, it } from 'vitest';
import {
  afterFailedSend,
  afterStop,
  focusAfterSettings,
  HELD_TEXT,
  heldAnnouncement,
  messageToSend,
  putBack,
  shouldReclaimFocus,
} from './messageBox';

describe('heldAnnouncement', () => {
  it('tells a screen reader the message waits while she is busy', () => {
    expect(heldAnnouncement('next question', true)).toBe(HELD_TEXT);
  });

  it('says nothing for an empty box or when the message was sent', () => {
    expect(heldAnnouncement('  ', true)).toBeNull();
    expect(heldAnnouncement('hello', false)).toBeNull();
  });
});

describe('focusAfterSettings', () => {
  const body = { name: 'body' };
  const closed = { openedFromGear: false, windowFocused: true, active: body, body };

  it('returns the keyboard to the gear that opened settings', () => {
    expect(focusAfterSettings({ ...closed, openedFromGear: true })).toBe('gear');
  });

  it('puts it in the message box when settings came from her menu or the tray', () => {
    expect(focusAfterSettings(closed)).toBe('box');
    expect(focusAfterSettings({ ...closed, active: null })).toBe('box');
  });

  it('leaves it alone after a click in another window closed the panel', () => {
    expect(focusAfterSettings({ ...closed, windowFocused: false })).toBeNull();
  });

  it('leaves it with a control that still has it', () => {
    expect(focusAfterSettings({ ...closed, active: { name: 'textarea' } })).toBeNull();
  });
});

describe('messageToSend', () => {
  it('sends the trimmed text when no reply is on its way', () => {
    expect(messageToSend('  play some jazz \n', false)).toBe('play some jazz');
  });

  it('holds the draft while a reply is on its way', () => {
    expect(messageToSend('next question', true)).toBeNull();
  });

  it('sends nothing for an empty box', () => {
    expect(messageToSend(' \n ', false)).toBeNull();
  });
});

describe('shouldReclaimFocus', () => {
  const body = { name: 'body' };
  const input = { name: 'textarea' };
  const startButton = { name: 'Start Jarvis' };
  const settingsField = { name: 'API key' };
  const bubble = { contains: (el: unknown) => el === startButton };

  it('takes the keyboard back when nothing holds it', () => {
    expect(shouldReclaimFocus(body, body, bubble)).toBe(true);
    expect(shouldReclaimFocus(null, body, bubble)).toBe(true);
  });

  it('takes it back from a bubble button that is about to vanish', () => {
    expect(shouldReclaimFocus(startButton, body, bubble)).toBe(true);
  });

  it('leaves it where the user put it', () => {
    expect(shouldReclaimFocus(settingsField, body, bubble)).toBe(false);
    expect(shouldReclaimFocus(settingsField, body, null)).toBe(false);
  });

  it('has nothing to do when the box already has it', () => {
    expect(shouldReclaimFocus(input, body, bubble)).toBe(false);
  });
});

describe('afterFailedSend', () => {
  const failed = { message: 'add milk', draft: '', unsent: null, mayHaveActed: false };

  it('puts the message back in an empty box and says so', () => {
    expect(afterFailedSend(failed)).toEqual({
      text: 'add milk',
      unsent: null,
      note: 'Your message is back in the box.',
    });
    expect(afterFailedSend({ ...failed, draft: ' \n' }).text).toBe('add milk');
  });

  it('leaves alone what was typed meanwhile and keeps the message for the button', () => {
    const after = afterFailedSend({ ...failed, draft: 'and then' });
    expect(after).toMatchObject({ text: 'and then', unsent: 'add milk' });
    expect(after.note).toContain('kept here');
  });

  it('loses none when a second message fails too', () => {
    const second = { ...failed, message: 'add eggs', unsent: 'add milk' };
    expect(afterFailedSend(second)).toMatchObject({ text: 'add eggs', unsent: 'add milk' });
    expect(afterFailedSend({ ...second, draft: 'more' }).unsent).toBe('add milk\nadd eggs');
  });

  it('warns before a message that may have worked is sent again', () => {
    for (const draft of ['', 'and then']) {
      const { note } = afterFailedSend({ ...failed, draft, mayHaveActed: true });
      expect(note).toContain('may already have acted');
    }
  });
});

describe('putBack', () => {
  it('puts the kept message above what is in the box', () => {
    expect(putBack('add milk', 'and then')).toBe('add milk\nand then');
    expect(putBack('add milk', '  ')).toBe('add milk');
  });
});

describe('a reply that was stopped', () => {
  it('gives the message back to an empty box, to change and send again', () => {
    expect(
      afterStop({ message: 'play jazz', draft: ' ', mayHaveActed: false, partly: false }),
    ).toEqual({
      text: 'play jazz',
      restored: true,
      note: 'Your message is back in the box.',
    });
  });

  it('says where a reply that was partly written ends', () => {
    expect(
      afterStop({ message: 'tell me a story', draft: '', mayHaveActed: false, partly: true }).note,
    ).toBe('You stopped me here. Your message is back in the box.');
  });

  it('leaves what was typed meanwhile, and says when something may have been done', () => {
    expect(
      afterStop({ message: 'play jazz', draft: 'play lofi', mayHaveActed: true, partly: false }),
    ).toEqual({
      text: 'play lofi',
      restored: false,
      note: 'Jarvis may already have done part of it.',
    });
    expect(
      afterStop({ message: 'play jazz', draft: 'play lofi', mayHaveActed: false, partly: false })
        .note,
    ).toBeUndefined();
  });
});

import { describe, expect, it } from 'vitest';
import {
  focusAfterSettings,
  HELD_TEXT,
  heldAnnouncement,
  messageToSend,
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

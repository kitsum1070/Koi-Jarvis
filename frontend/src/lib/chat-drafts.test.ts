import { afterEach, describe, expect, it } from 'vitest';
import { draftKey, readDraft, writeDraft } from './chat-drafts';

afterEach(() => {
  writeDraft('chat-a', '');
  writeDraft('chat-b', '');
  writeDraft('', '');
});

describe('chat drafts', () => {
  it('keeps one draft per conversation', () => {
    writeDraft('chat-a', 'for A');
    writeDraft('chat-b', 'for B');

    expect(readDraft('chat-a')).toBe('for A');
    expect(readDraft('chat-b')).toBe('for B');
  });

  it('forgets a draft once it is cleared, as on send', () => {
    writeDraft('chat-a', 'sent now');
    writeDraft('chat-a', '');

    expect(readDraft('chat-a')).toBe('');
  });

  it('files a chat that has not started under its own key', () => {
    expect(draftKey(null)).toBe('');
    expect(draftKey('chat-a')).toBe('chat-a');
    writeDraft(draftKey(null), 'first words');
    expect(readDraft('')).toBe('first words');
    expect(readDraft('chat-a')).toBe('');
  });
});

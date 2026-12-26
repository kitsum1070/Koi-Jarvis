import { afterEach, describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { createElement } from 'react';
import type { ChatMessage } from '../types';
import { MessageDocuments } from '../components/Chat/MessageDocuments';
import {
  documentsForRequest,
  documentsRefused,
  forgetDocuments,
  isPicture,
  keepSentDocuments,
  moveDraftDocuments,
  readDraftDocuments,
  sentDocuments,
  writeDraftDocuments,
  type AttachedDocument,
} from './chat-documents';

const file = (id: string): AttachedDocument => ({ id, name: `${id}.pdf`, text: `text of ${id}` });
const message = (id: string, extra: Partial<ChatMessage> = {}): ChatMessage =>
  ({ id, role: 'user', content: id, timestamp: 0, ...extra });
const chat = ['one', 'two', 'three'].map((id) => message(id));

afterEach(() => {
  forgetDocuments('', chat);
  forgetDocuments('chat-a', []);
});

describe('files in a chat', () => {
  it('belong to one chat, move with it when it starts and go when it is deleted', () => {
    writeDraftDocuments('', [file('a')]);
    moveDraftDocuments('', 'chat-a');
    expect(readDraftDocuments('')).toEqual([]);
    expect(readDraftDocuments('chat-a')).toEqual([file('a')]);

    keepSentDocuments('one', [file('b')]);
    keepSentDocuments('two', [file('c')]);
    forgetDocuments('chat-a', [message('one')]);
    expect(readDraftDocuments('chat-a')).toEqual([]);
    expect(sentDocuments('one')).toEqual([]);
    expect(sentDocuments('two')).toEqual([file('c')]);
  });

  it('go with later questions, the latest four, never part of a message', () => {
    keepSentDocuments('one', [file('a'), file('b')]);
    keepSentDocuments('three', [file('c'), file('d')]);
    expect(documentsForRequest(chat, true)).toEqual(new Map([
      ['three', [{ name: 'c.pdf', text: 'text of c' }, { name: 'd.pdf', text: 'text of d' }]],
      ['one', [{ name: 'a.pdf', text: 'text of a' }, { name: 'b.pdf', text: 'text of b' }]],
    ]));
    keepSentDocuments('three', [file('c'), file('d'), file('e')]);
    expect([...documentsForRequest(chat, true).keys()]).toEqual(['three']);
    expect(documentsForRequest(chat.slice(0, 2), false).size).toBe(0);
  });
});

describe('telling pictures from files', () => {
  it('goes by the type, and by the name when Windows gives none', () => {
    expect(isPicture({ name: 'a.png', type: 'image/png' })).toBe(true);
    expect(isPicture({ name: 'IMG_1.HEIC', type: '' })).toBe(true);
    expect(isPicture({ name: 'notes.md', type: '' })).toBe(false);
    expect(isPicture({ name: 'scan.png.pdf', type: 'application/pdf' })).toBe(false);
  });
});

describe('whether files can go', () => {
  it('gives the reason, and Deep Research comes first', () => {
    const no = { state: 'no', reason: 'It runs in the cloud.' } as const;
    expect(documentsRefused(false, no)).toBe('It runs in the cloud.');
    expect(documentsRefused(true, no)).toContain('Deep Research');
    expect(documentsRefused(false, { state: 'unknown' })).toBeNull();
  });
});

describe('a sent message', () => {
  const sent = message('one', { documentNames: ['plan.docx', 'week6.pptx'] });

  it('shows its files while the page has them, and says so once they are gone', () => {
    keepSentDocuments('one', [file('a'), file('b')]);
    const shown = renderToStaticMarkup(createElement(MessageDocuments, { message: sent }));
    expect(shown).toContain('aria-label="Attached files"');
    expect(shown).toContain('week6.pptx</span>');

    keepSentDocuments('one', []);
    const later = renderToStaticMarkup(createElement(MessageDocuments, { message: sent }));
    expect(later).toContain('plan.docx, week6.pptx were attached here.');
    expect(later).toContain('only while its page is open');
    expect(renderToStaticMarkup(createElement(MessageDocuments, { message: message('two') }))).toBe('');
  });
});

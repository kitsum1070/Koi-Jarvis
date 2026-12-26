import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ChatMessage } from '../types';
import {
  forgetPictures,
  keepSentPictures,
  moveDraftPictures,
  pastedFiles,
  pictureSize,
  picturesForRequest,
  picturesRefused,
  readDraftPictures,
  readPicture,
  sentPictures,
  writeDraftPictures,
  type Picture,
} from './chat-pictures';

const picture = (id: string): Picture => ({ id, data: `data-${id}` });
const message = (id: string): ChatMessage => ({ id, role: 'user', content: id, timestamp: 0 });

afterEach(() => {
  writeDraftPictures('', []);
  forgetPictures('', ['one', 'two', 'three', 'four'].map(message));
  vi.unstubAllGlobals();
});

describe('unsent pictures', () => {
  it('belong to one chat and move with it when it starts', () => {
    writeDraftPictures('', [picture('a')]);
    writeDraftPictures('chat-b', [picture('b')]);
    moveDraftPictures('', 'chat-a');

    expect(readDraftPictures('')).toEqual([]);
    expect(readDraftPictures('chat-a')).toEqual([picture('a')]);
    moveDraftPictures('', 'chat-b');
    expect(readDraftPictures('chat-b')).toEqual([picture('b')]);
  });
});

describe('sent pictures', () => {
  it('are forgotten with their chat, and no others are', () => {
    keepSentPictures('one', [picture('a')]);
    keepSentPictures('two', [picture('b')]);
    writeDraftPictures('gone', [picture('c')]);
    writeDraftPictures('', [picture('d')]);
    forgetPictures('gone', [message('one')]);

    expect(sentPictures('one')).toEqual([]);
    expect(sentPictures('two')).toEqual([picture('b')]);
    expect(readDraftPictures('gone')).toEqual([]);
    expect(readDraftPictures('')).toEqual([picture('d')]);
  });
});

describe('the pictures of a request', () => {
  const chat = ['one', 'two', 'three', 'four'].map(message);

  it('are the latest four, never part of a message', () => {
    keepSentPictures('one', [picture('a')]);
    keepSentPictures('two', [picture('b'), picture('c')]);
    keepSentPictures('four', [picture('d'), picture('e')]);
    expect(picturesForRequest(chat, true)).toEqual(new Map([
      ['four', ['data-d', 'data-e']],
      ['two', ['data-b', 'data-c']],
    ]));

    keepSentPictures('four', [picture('d'), picture('e'), picture('f')]);
    expect([...picturesForRequest(chat, true).keys()]).toEqual(['four']);
  });

  it('are only the last message\'s when earlier ones may not go', () => {
    keepSentPictures('two', [picture('b')]);
    expect(picturesForRequest(chat, false).size).toBe(0);
    keepSentPictures('four', [picture('d')]);
    expect([...picturesForRequest(chat, false).keys()]).toEqual(['four']);
  });
});

describe('the size of a picture', () => {
  it('shrinks large ones to the same shape and leaves small ones', () => {
    expect(pictureSize(800, 600)).toEqual({ width: 800, height: 600 });
    const screen = pictureSize(3840, 2160);
    expect(screen.width / screen.height).toBeCloseTo(16 / 9, 2);
    expect(screen.width * screen.height).toBeLessThanOrEqual(1_205_000);
    expect(screen.width).toBeGreaterThan(1400);
    expect(pictureSize(1, 9_000_000).width).toBe(1);
  });
});

describe('reading a picture', () => {
  function browser(width: number, height: number) {
    const context = { fillRect: vi.fn(), drawImage: vi.fn(), fillStyle: '' };
    const canvas = { width: 0, height: 0, getContext: () => context, toDataURL: () => 'data:image/jpeg;base64,abc' };
    const close = vi.fn();
    vi.stubGlobal('createImageBitmap', async () => ({ width, height, close }));
    vi.stubGlobal('document', { createElement: () => canvas });
    return { canvas, context, close };
  }

  it('draws it on white, large enough for the model, and frees it', async () => {
    const { canvas, context, close } = browser(400, 5);
    expect((await readPicture(new Blob())).data).toBe('abc');
    expect([canvas.width, canvas.height]).toEqual([400, 32]);
    expect(context.fillStyle).toBe('white');
    expect(context.drawImage).toHaveBeenCalledWith(expect.anything(), 0, 0, 400, 5);
    expect(close).toHaveBeenCalled();
  });

  it('fails for a file that is not a picture', async () => {
    vi.stubGlobal('createImageBitmap', async () => { throw new Error('not a picture'); });
    await expect(readPicture(new Blob())).rejects.toThrow();
  });
});

describe('pasting', () => {
  const clipboard = (types: string[], ...files: string[]) =>
    ({ types, files: files.map((name) => new File([], name)) }) as unknown as DataTransfer;

  it('takes a copied picture', () => {
    expect(pastedFiles(clipboard(['Files'], 'image.png'))).toHaveLength(1);
    expect(pastedFiles(clipboard(['text/html', 'Files'], 'image.png'))).toHaveLength(1);
  });

  it('pastes text as usual, also when Word or Excel adds a picture of it', () => {
    expect(pastedFiles(clipboard(['text/plain']))).toBeNull();
    expect(pastedFiles(clipboard(['text/plain', 'text/html', 'Files'], 'image.png'))).toBeNull();
    expect(pastedFiles(clipboard([]))).toBeNull();
  });
});

describe('whether pictures can go', () => {
  it('gives the reason, and Deep Research comes first', () => {
    const no = { state: 'no', reason: 'It runs in the cloud.' } as const;
    expect(picturesRefused(false, no)).toBe('It runs in the cloud.');
    expect(picturesRefused(true, no)).toContain('Deep Research');
    expect(picturesRefused(true, { state: 'yes' })).toContain('Deep Research');
    expect(picturesRefused(false, { state: 'unknown' })).toBeNull();
  });
});

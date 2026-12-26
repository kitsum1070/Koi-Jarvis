import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  countMemories, deleteMemory, fetchMemories, MemoryGoneError, plural, searchMemories, shortText, withoutMemory, type Memories,
} from './memories';

const fetchMock = vi.fn<typeof fetch>();
const memory = (id: string, text: string) => ({ id, text, created_at: null, held_back: false });
const memories: Memories = {
  learning: true,
  places: [
    { place: 'learned', in_use: true, read_in_part: false, readable: true, memories: [memory('1', 'Likes green tea'), memory('2', 'Plays chess')] },
    { place: 'notes', in_use: true, read_in_part: false, readable: true, memories: [memory('1', 'Tea at four')] },
  ],
  files: [],
};

function answer(status: number, body: unknown) {
  fetchMock.mockResolvedValueOnce(new Response(typeof body === 'string' ? body : JSON.stringify(body), { status }));
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('localStorage', { getItem: () => JSON.stringify({ apiKey: 'key-1' }) });
});
afterEach(() => vi.unstubAllGlobals());

describe('memory requests', () => {
  it('deletes the one memory it was given, with the API key', async () => {
    answer(200, { deleted: true });
    await deleteMemory('notes', 'a/b');

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/v1/memories/notes/a%2Fb');
    expect(init?.method).toBe('DELETE');
    expect(init?.headers).toMatchObject({ Authorization: 'Bearer key-1' });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('tells a memory that is already gone from a failed delete', async () => {
    answer(404, { detail: 'This memory was already gone.' });
    await expect(deleteMemory('notes', '1')).rejects.toBeInstanceOf(MemoryGoneError);

    answer(503, { detail: 'Jarvis could not delete this memory. Try again.' });
    const failed = deleteMemory('notes', '1');
    await expect(failed).rejects.toThrow('could not delete');
    await expect(failed).rejects.not.toBeInstanceOf(MemoryGoneError);
  });

  it('asks for a restart when the server is older than the page', async () => {
    answer(404, { detail: 'Not Found' });
    await expect(fetchMemories()).rejects.toThrow('Restart Jarvis');
    answer(200, '<!doctype html>');
    await expect(fetchMemories()).rejects.toThrow('Restart Jarvis');
  });

  it('has a plain message for anything else', async () => {
    answer(500, '<html>');
    await expect(fetchMemories()).rejects.toThrow('Could not load the memories. Try again.');
    answer(401, { detail: 'Invalid API key' });
    await expect(fetchMemories()).rejects.toThrow('Invalid API key');
    fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch'));
    await expect(deleteMemory('notes', '1')).rejects.toThrow('Jarvis is not reachable');
  });
});

it('removes a memory only from its own place', () => {
  const next = withoutMemory(memories, 'learned', '1');
  expect(next.places.map((group) => group.memories.map((m) => m.text))).toEqual([['Plays chess'], ['Tea at four']]);
  expect(countMemories(memories)).toBe(3);
  expect(countMemories(next)).toBe(2);
});

it('finds memories that contain every word', () => {
  const texts = (query: string) => searchMemories(memories.places, query).flatMap((group) => group.memories.map((m) => m.text));
  expect(texts(' TEA ')).toEqual(['Likes green tea', 'Tea at four']);
  expect(texts('tea likes')).toEqual(['Likes green tea']);
  expect(texts('coffee')).toEqual([]);
  expect(texts(' ')).toHaveLength(3);
});

it('shortens text without splitting a character', () => {
  expect(shortText('one\n two')).toBe('one two');
  expect(shortText('🍵🍵🍵', 2)).toBe('🍵🍵…');
  expect(plural(1, 'memory', 'memories')).toBe('1 memory');
});

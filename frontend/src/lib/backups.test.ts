import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cancelRestore, deleteBackup, fetchBackups, fileSize, inWords, makeBackup, requestRestore, timeInSentence } from './backups';

const fetchMock = vi.fn<typeof fetch>();
const state = { automatic: true, keep: 14, folder: 'x', problem: null, parts: [], backups: [], waiting: null, last_restore: null };

function answer(status: number, body: unknown) {
  fetchMock.mockResolvedValueOnce(new Response(typeof body === 'string' ? body : JSON.stringify(body), { status }));
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('localStorage', { getItem: () => JSON.stringify({ apiKey: 'key-1' }) });
});
afterEach(() => vi.unstubAllGlobals());

describe('backup requests', () => {
  it('asks for a restore of the chosen parts, with the API key', async () => {
    answer(200, state);
    await expect(requestRestore('2026-12-22-080000-daily', ['lists'])).resolves.toEqual(state);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/v1/backups/2026-12-22-080000-daily/restore');
    expect(init?.method).toBe('POST');
    expect(init?.headers).toMatchObject({ Authorization: 'Bearer key-1' });
    expect(JSON.parse(String(init?.body))).toEqual({ parts: ['lists'] });
  });

  it('uses its own address for each change', async () => {
    for (const request of [makeBackup, () => deleteBackup('a/b'), cancelRestore]) {
      answer(200, state);
      await request();
    }
    expect(fetchMock.mock.calls.map(([url, init]) => `${init?.method} ${url}`)).toEqual([
      'POST /v1/backups', 'DELETE /v1/backups/a%2Fb', 'DELETE /v1/backups/waiting',
    ]);
  });

  it('passes on why a backup was refused', async () => {
    answer(409, { detail: 'The disk is full.' });
    await expect(makeBackup()).rejects.toThrow('The disk is full.');
    answer(404, { detail: 'This backup is gone.' });
    await expect(deleteBackup('a')).rejects.toThrow('This backup is gone.');
  });

  it('asks for a restart when the server is older than the page', async () => {
    answer(404, { detail: 'Not Found' });
    await expect(fetchBackups()).rejects.toThrow('Restart Jarvis');
    answer(405, { detail: 'Method Not Allowed' });
    await expect(makeBackup()).rejects.toThrow('Restart Jarvis');
    answer(200, '<!doctype html>');
    await expect(fetchBackups()).rejects.toThrow('Restart Jarvis');
  });

  it('has a plain message for anything else', async () => {
    answer(500, '<html>');
    await expect(fetchBackups()).rejects.toThrow('Could not load the backups. Try again.');
    answer(502, '');
    await expect(fetchBackups()).rejects.toThrow('Jarvis is not reachable');
    fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch'));
    await expect(fetchBackups()).rejects.toThrow('Jarvis is not reachable');
  });
});

it('writes sizes, names and times as people do', () => {
  expect([fileSize(10), fileSize(640 * 1024), fileSize(12.34 * 1024 ** 2), fileSize(2 * 1024 ** 3)])
    .toEqual(['1 KB', '640 KB', '12.3 MB', '2 GB']);
  expect([inWords([]), inWords(['Lists']), inWords(['Lists', 'Memories']), inWords(['a', 'b', 'c']), inWords(['a', 'b and c'])])
    .toEqual(['', 'Lists', 'Lists and Memories', 'a, b and c', 'a, and b and c']);
  const now = new Date(2026, 11, 22, 9, 0);
  expect(timeInSentence(now.getTime() / 1000, now)).toMatch(/^today, /);
});

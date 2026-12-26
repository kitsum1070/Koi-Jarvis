import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fetchToolSelection, switchTool, toolGroups, type ToolChoice } from './tool-choices';

const fetchMock = vi.fn<typeof fetch>();
const selection = { tools: [], fixed: [], restart_needed: false, agent_uses_tools: true };

function answer(status: number, body: unknown) {
  fetchMock.mockResolvedValueOnce(new Response(typeof body === 'string' ? body : JSON.stringify(body), { status }));
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('localStorage', { getItem: () => JSON.stringify({ apiKey: 'key-1' }) });
});
afterEach(() => vi.unstubAllGlobals());

describe('tool selection requests', () => {
  it('sends only the switched tool, with the API key', async () => {
    answer(200, selection);
    await expect(switchTool('weather', false)).resolves.toEqual(selection);

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/v1/tools/selection');
    expect(init?.method).toBe('PUT');
    expect(init?.headers).toMatchObject({ Authorization: 'Bearer key-1' });
    expect(JSON.parse(String(init?.body))).toEqual({ changes: { weather: false } });
  });

  it('passes on the reason a change was refused', async () => {
    answer(409, { detail: 'Leave at least one tool on.' });
    await expect(switchTool('think', false)).rejects.toThrow('Leave at least one tool on.');
  });

  it('asks for a restart when the server is older than the page', async () => {
    answer(404, { detail: 'Not Found' });
    await expect(fetchToolSelection()).rejects.toThrow('Restart Jarvis');
    answer(405, { detail: 'Method Not Allowed' });
    await expect(switchTool('think', true)).rejects.toThrow('Restart Jarvis');
  });

  it('has a plain message for anything else', async () => {
    answer(502, '<html>');
    await expect(switchTool('think', true)).rejects.toThrow('Could not save. Try again.');
    answer(422, { detail: [{ msg: 'bad' }] });
    await expect(fetchToolSelection()).rejects.toThrow('Could not load the tools. Try again.');
    fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch'));
    await expect(fetchToolSelection()).rejects.toThrow('Jarvis is not reachable');
  });
});

it('keeps groups and tools in the order the server sent', () => {
  const tool = (name: string, group: string) => ({ name, group }) as ToolChoice;
  const groups = toolGroups([tool('a', 'Two'), tool('b', 'One'), tool('c', 'Two')]);
  expect(groups.map(([group, tools]) => [group, tools.map((t) => t.name)])).toEqual([['Two', ['a', 'c']], ['One', ['b']]]);
});

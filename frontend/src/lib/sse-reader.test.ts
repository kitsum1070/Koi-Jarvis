import { describe, expect, it } from 'vitest';
import { readSseLines } from './sse-reader';

function body(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const c of chunks) controller.enqueue(encoder.encode(c));
      controller.close();
    },
  });
}

async function collect(chunks: string[]) {
  const out = [];
  for await (const line of readSseLines(body(chunks))) out.push(line);
  return out;
}

describe('readSseLines', () => {
  it('yields data lines with the event name before them', async () => {
    expect(
      await collect(['data: {"a":1}\n\n', 'event: tool_call_start\ndata: {"tool":"x"}\n\n']),
    ).toEqual([
      { event: undefined, data: '{"a":1}' },
      { event: 'tool_call_start', data: '{"tool":"x"}' },
    ]);
  });

  it('keeps lines and event names that are split across chunks', async () => {
    expect(await collect(['event: tool_', 'call_end\n', 'data: {"ok"', ':true}\n\n'])).toEqual([
      { event: 'tool_call_end', data: '{"ok":true}' },
    ]);
  });

  it('applies an event name to one data line and clears it on a blank line', async () => {
    expect(await collect(['event: a\ndata: 1\ndata: 2\n\nevent: b\n\ndata: 3\n\n'])).toEqual([
      { event: 'a', data: '1' },
      { event: undefined, data: '2' },
      { event: undefined, data: '3' },
    ]);
  });

  it('passes [DONE] through and ignores comments and a trailing partial line', async () => {
    expect(await collect([': ping\n', 'data: [DONE]\n\n', 'data: cut'])).toEqual([
      { event: undefined, data: '[DONE]' },
    ]);
  });

  it('releases the body when the caller stops early', async () => {
    const stream = body(['data: 1\n\ndata: 2\n\n']);
    for await (const line of readSseLines(stream)) {
      expect(line.data).toBe('1');
      break;
    }
    expect(stream.locked).toBe(false);
  });
});

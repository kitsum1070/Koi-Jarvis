import { describe, expect, it } from 'vitest';
import { trimHistory } from './agent';
import type { ChatMessage } from './providers/types';

describe('trimHistory', () => {
  it('leaves short histories alone', () => {
    const h: ChatMessage[] = [{ role: 'user', content: 'hi' }];
    expect(trimHistory(h, 4)).toBe(h);
  });

  it('cuts from the front but never starts on a tool or assistant turn', () => {
    const h: ChatMessage[] = [
      { role: 'user', content: '1' },
      { role: 'assistant', content: '', toolCalls: [{ id: 'x', name: 't', args: {} }] },
      { role: 'tool', toolCallId: 'x', name: 't', content: 'r' },
      { role: 'assistant', content: 'done' },
      { role: 'user', content: '2' },
      { role: 'assistant', content: 'ok' },
    ];
    const out = trimHistory(h, 4);
    expect(out[0]).toEqual({ role: 'user', content: '2' });
    expect(out).toHaveLength(2);
  });
});

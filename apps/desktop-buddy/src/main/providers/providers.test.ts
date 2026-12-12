import { describe, expect, it } from 'vitest';
import { toGeminiContents } from './gemini';
import { fromOllamaToolCalls, toOllamaMessages } from './ollama';
import type { ChatMessage } from './types';

const exchange: ChatMessage[] = [
  { role: 'user', content: 'bg music' },
  {
    role: 'assistant',
    content: '',
    toolCalls: [{ id: 'c1', name: 'play_background_music', args: {} }],
  },
  { role: 'tool', toolCallId: 'c1', name: 'play_background_music', content: 'Now playing: Lofi' },
  { role: 'assistant', content: 'Playing Lofi for you.' },
];

describe('toOllamaMessages', () => {
  it('puts the system prompt first and keeps tool names on results', () => {
    const out = toOllamaMessages('sys', exchange);
    expect(out[0]).toEqual({ role: 'system', content: 'sys' });
    expect(out[2]?.tool_calls?.[0]?.function.name).toBe('play_background_music');
    expect(out[3]).toMatchObject({ role: 'tool', tool_name: 'play_background_music' });
  });
});

describe('fromOllamaToolCalls', () => {
  it('gives each call an id and defaults missing arguments', () => {
    const calls = fromOllamaToolCalls({
      role: 'assistant',
      content: '',
      tool_calls: [{ function: { name: 'stop_music', arguments: undefined as never } }],
    });
    expect(calls[0]?.name).toBe('stop_music');
    expect(calls[0]?.args).toEqual({});
    expect(calls[0]?.id).toMatch(/^ollama-/);
  });
});

describe('toGeminiContents', () => {
  it('maps roles and folds consecutive tool results into one user turn', () => {
    const two: ChatMessage[] = [
      exchange[0]!,
      {
        role: 'assistant',
        content: '',
        toolCalls: [
          { id: 'a', name: 'stop_music', args: {} },
          { id: 'b', name: 'start_voice_clip', args: {} },
        ],
      },
      { role: 'tool', toolCallId: 'a', name: 'stop_music', content: 'Music stopped.' },
      { role: 'tool', toolCallId: 'b', name: 'start_voice_clip', content: 'boom', isError: true },
    ];
    const out = toGeminiContents(two);
    expect(out.map((c) => c.role)).toEqual(['user', 'model', 'user']);
    expect(out[1]?.parts).toHaveLength(2);
    expect(out[2]?.parts).toHaveLength(2);
    expect(out[2]?.parts?.[1]?.functionResponse?.response).toEqual({ error: 'boom' });
  });
});

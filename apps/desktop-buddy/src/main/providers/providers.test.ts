import { afterEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_SETTINGS, type SecretName } from '@shared/types';
import type { JarvisClient } from '../jarvis/client';
import { createProvider } from './index';
import { replayableContent, toClaudeMessages } from './claude';
import { toGeminiContents } from './gemini';
import { fromOllamaToolCalls, toOllamaMessages } from './ollama';
import type { ChatMessage, ChatRequest, ToolDef } from './types';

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

describe('toClaudeMessages', () => {
  it('rebuilds turns of other models and folds tool results into one user turn', () => {
    const out = toClaudeMessages([
      ...exchange.slice(0, 3),
      { role: 'tool', toolCallId: 'c2', name: 'stop_music', content: 'boom', isError: true },
      { role: 'assistant', content: '' },
    ]);
    expect(out).toEqual([
      { role: 'user', content: 'bg music' },
      {
        role: 'assistant',
        content: [{ type: 'tool_use', id: 'c1', name: 'play_background_music', input: {} }],
      },
      {
        role: 'user',
        content: [
          { type: 'tool_result', tool_use_id: 'c1', content: 'Now playing: Lofi' },
          { type: 'tool_result', tool_use_id: 'c2', content: 'boom', is_error: true },
        ],
      },
    ]);
  });

  it('repeats its own turns exactly, signed thinking included', () => {
    const content = [
      { type: 'thinking', thinking: '', signature: 'sig' },
      { type: 'text', text: 'Hi' },
    ];
    const out = toClaudeMessages([
      { role: 'assistant', content: 'Hi', raw: { provider: 'claude', content } },
    ]);
    expect(out).toEqual([{ role: 'assistant', content }]);
  });

  it('leaves out what a model that declined was thinking or calling', () => {
    const kept = replayableContent([
      { type: 'thinking' },
      { type: 'text' },
      { type: 'tool_use' },
      { type: 'fallback' },
      { type: 'thinking' },
      { type: 'tool_use' },
    ]);
    expect(kept.map((b) => b.type)).toEqual(['text', 'fallback', 'thinking', 'tool_use']);
  });
});

describe('fallback models over the network', () => {
  const tool: ToolDef = {
    name: 'set_music_volume',
    description: 'Set the volume.',
    parameters: {
      type: 'object',
      properties: { volume: { type: 'integer' } },
      required: ['volume'],
    },
  };
  const request: ChatRequest = {
    system: 'sys',
    messages: [{ role: 'user', content: 'quieter' }],
    tools: [tool],
  };

  /** Every request goes to `answer`; the real SDKs run on top of it. */
  function serve(answer: (url: string) => Response) {
    const sent: { url: string; headers: Headers; body: Record<string, unknown> }[] = [];
    vi.stubGlobal('fetch', async (input: string | URL | Request, init?: RequestInit) => {
      const url = input instanceof Request ? input.url : String(input);
      const body = typeof init?.body === 'string' ? JSON.parse(init.body) : {};
      sent.push({ url, headers: new Headers(init?.headers), body });
      return answer(url);
    });
    return sent;
  }

  const provider = (id: 'ollama' | 'gemini' | 'claude') =>
    createProvider(
      id,
      { ...DEFAULT_SETTINGS, ollamaUrl: 'http://127.0.0.1:11434/' },
      (name: SecretName) => `key-${name}`,
      {} as JarvisClient,
    );

  afterEach(() => vi.unstubAllGlobals());

  it('asks for a key before using a cloud model', () => {
    for (const id of ['gemini', 'claude'] as const) {
      expect(() => createProvider(id, DEFAULT_SETTINGS, () => null, {} as JarvisClient)).toThrow(
        /API key saved/,
      );
    }
  });

  it('talks to Ollama with thinking off', async () => {
    const sent = serve(() =>
      Response.json({
        message: {
          role: 'assistant',
          content: '',
          tool_calls: [{ function: { name: tool.name, arguments: { volume: 30 } } }],
        },
      }),
    );
    const res = await provider('ollama').chat(request);
    expect(res.toolCalls).toMatchObject([{ name: tool.name, args: { volume: 30 } }]);
    expect(sent[0]!.url).toBe('http://127.0.0.1:11434/api/chat');
    expect(sent[0]!.body).toMatchObject({
      model: DEFAULT_SETTINGS.models.ollama,
      stream: false,
      think: false,
      tools: [{ type: 'function', function: { name: tool.name } }],
    });
  });

  it('lists the models Ollama has, and passes its errors on', async () => {
    serve((url) =>
      url.endsWith('/api/tags')
        ? Response.json({ models: [{ name: 'qwen3:8b' }] })
        : new Response('model not found', { status: 404 }),
    );
    expect(await provider('ollama').listModels()).toEqual(['qwen3:8b']);
    await expect(provider('ollama').chat(request)).rejects.toThrow('Ollama 404: model not found');
  });

  it('reads a tool call from Gemini', async () => {
    const sent = serve(() =>
      Response.json({
        candidates: [
          {
            content: {
              role: 'model',
              parts: [{ functionCall: { name: tool.name, args: { volume: 30 } } }],
            },
          },
        ],
      }),
    );
    const res = await provider('gemini').chat(request);
    expect(res.text).toBe('');
    expect(res.toolCalls).toMatchObject([{ name: tool.name, args: { volume: 30 } }]);
    expect(res.toolCalls[0]!.id).toMatch(/^gemini-/);
    expect(sent[0]!.url).toContain(DEFAULT_SETTINGS.models.gemini);
    expect([...sent[0]!.headers.values()].join(' ')).toContain('key-gemini');
  });

  const claudeSays = (extra: object) =>
    Response.json({ id: 'm', type: 'message', role: 'assistant', content: [], ...extra });

  it('reads text and a tool call from Claude, and keeps the turn to repeat it', async () => {
    const content = [
      { type: 'text', text: 'One moment.' },
      { type: 'tool_use', id: 'c1', name: tool.name, input: { volume: 30 } },
    ];
    const sent = serve(() => claudeSays({ stop_reason: 'tool_use', content }));
    const res = await provider('claude').chat(request);
    expect(res).toEqual({
      text: 'One moment.',
      toolCalls: [{ id: 'c1', name: tool.name, args: { volume: 30 } }],
      raw: { provider: 'claude', content },
    });
    expect([...sent[0]!.headers.values()].join(' ')).toContain('key-claude');
    expect(sent[0]!.body['tools']).toMatchObject([
      { name: tool.name, strict: true, input_schema: { additionalProperties: false } },
    ]);
  });

  it('turns a refusal or a rejected key into an error to show', async () => {
    serve(() =>
      claudeSays({
        stop_reason: 'refusal',
        stop_details: { type: 'refusal', category: null, explanation: 'Not allowed.' },
        content: [{ type: 'text', text: 'partial' }],
      }),
    );
    await expect(provider('claude').chat(request)).rejects.toThrow(
      'Claude declined the request: Not allowed.',
    );
    serve(() =>
      Response.json(
        { type: 'error', error: { type: 'authentication_error', message: 'invalid x-api-key' } },
        { status: 401 },
      ),
    );
    await expect(provider('claude').chat(request)).rejects.toThrow('Claude API key was rejected');
  });

  it('lists the newest Claude models first', async () => {
    serve(() =>
      Response.json({
        data: [
          { id: 'older', created_at: '2025-01-01T00:00:00Z' },
          { id: 'newer', created_at: '2026-01-01T00:00:00Z' },
        ],
        has_more: false,
      }),
    );
    expect(await provider('claude').listModels()).toEqual(['newer', 'older']);
  });
});

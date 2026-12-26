import { describe, expect, it, vi } from 'vitest';
import { Agent, NoAnswerError, trimHistory } from './agent';
import { JarvisOfflineError, type JarvisClient } from './jarvis/client';
import type { ChatMessage, ChatRequest, ChatResponse, ToolCall } from './providers/types';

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

describe('Agent with a fallback model', () => {
  const call = (name: string, args = {}): ToolCall => ({ id: `id-${name}`, name, args });

  /** A model that gives these answers in turn, and the history it saw each time. */
  function setup(answers: ChatResponse[], runTool: JarvisClient['runTool']) {
    const seen: ChatMessage[][] = [];
    const chat = async (request: ChatRequest) => {
      seen.push([...request.messages]);
      return answers[Math.min(seen.length, answers.length) - 1]!;
    };
    const agent = new Agent(() => ({ id: 'fake', chat, listModels: async () => [] }), {
      jarvis: { runTool } as JarvisClient,
    });
    return { agent, seen };
  }

  it('runs the tool in Jarvis and lets the model tell the user', async () => {
    const runTool = vi.fn(async () => 'Volume set to 30.');
    const { agent, seen } = setup(
      [
        { text: '', toolCalls: [call('set_music_volume', { volume: 30 })] },
        { text: ' Turned it down. ', toolCalls: [] },
      ],
      runTool,
    );
    const moods: string[] = [];
    expect(await agent.handle('quieter', (m) => moods.push(m))).toBe('Turned it down.');
    expect(runTool).toHaveBeenCalledWith('set_music_volume', { volume: 30 }, undefined);
    expect(moods).toEqual(['thinking', 'working', 'thinking']);
    expect(seen[1]!.at(-1)).toEqual({
      role: 'tool',
      toolCallId: 'id-set_music_volume',
      name: 'set_music_volume',
      content: 'Volume set to 30.',
      isError: false,
    });
  });

  it('tells the model what went wrong instead of failing the reply', async () => {
    const runTool = vi.fn(async (name: string) => {
      if (name === 'stop_music') throw new JarvisOfflineError('http://127.0.0.1:8000');
      throw new Error('yt-dlp was not found.');
    });
    const { agent, seen } = setup(
      [
        {
          text: '',
          toolCalls: [call('stop_music'), call('play_background_music'), call('format_disk')],
        },
        { text: 'That did not work.', toolCalls: [] },
      ],
      runTool,
    );
    expect(await agent.handle('music', () => {})).toBe('That did not work.');
    const results = seen[1]!.filter((m) => m.role === 'tool');
    expect(results.map((m) => m.content)).toEqual([
      'Error: Jarvis is not running, so that cannot be done right now.',
      'Error: yt-dlp was not found.',
      'Error: Unknown tool format_disk',
    ]);
    expect(results.every((m) => m.isError)).toBe(true);
    expect(runTool).toHaveBeenCalledTimes(2);
  });

  it('stops a model that never stops calling tools', async () => {
    const runTool = vi.fn(async () => 'Music stopped.');
    const { agent } = setup([{ text: '', toolCalls: [call('stop_music')] }], runTool);
    expect(await agent.handle('stop', () => {})).toBe('I ran out of steps before finishing that.');
    expect(runTool).toHaveBeenCalledTimes(5);
  });

  it('forgets a turn that failed, so sending it again does not say it twice', async () => {
    const seen: ChatMessage[][] = [];
    const answers: (ChatResponse | Error)[] = [
      { text: 'Hello.', toolCalls: [] },
      { text: '', toolCalls: [call('stop_music')] },
      new Error('The model is not loaded.'),
      { text: 'Stopped.', toolCalls: [] },
    ];
    const chat = async (request: ChatRequest) => {
      seen.push([...request.messages]);
      const answer = answers[seen.length - 1]!;
      if (answer instanceof Error) throw answer;
      return answer;
    };
    const agent = new Agent(() => ({ id: 'fake', chat, listModels: async () => [] }), {
      jarvis: { runTool: async () => 'Music stopped.' } as unknown as JarvisClient,
    });
    await agent.handle('hi', () => {});
    await expect(agent.handle('stop', () => {})).rejects.toThrow('The model is not loaded.');
    await agent.handle('stop', () => {});
    expect(seen.at(-1)!.map((m) => m.content)).toEqual(['hi', 'Hello.', 'stop']);
  });

  it('does not bring back a conversation forgotten while a message was failing', async () => {
    const seen: ChatMessage[][] = [];
    const agent: Agent = new Agent(
      () => ({
        id: 'fake',
        chat: async (request: ChatRequest) => {
          seen.push([...request.messages]);
          if (seen.length !== 2) return { text: 'Hello.', toolCalls: [] };
          agent.reset();
          throw new Error('The model is not loaded.');
        },
        listModels: async () => [],
      }),
      { jarvis: {} as JarvisClient },
    );
    await agent.handle('one', () => {});
    await expect(agent.handle('two', () => {})).rejects.toThrow();
    await agent.handle('three', () => {});
    expect(seen.at(-1)).toEqual([{ role: 'user', content: 'three' }]);
  });

  it('remembers that a reply was stopped, with a result for every tool asked for', async () => {
    const stop = new AbortController();
    const runTool = vi.fn(async () => {
      stop.abort();
      throw new DOMException('aborted', 'AbortError');
    });
    const { agent, seen } = setup(
      [
        { text: '', toolCalls: [call('stop_music'), call('start_voice_clip')] },
        { text: 'Sure.', toolCalls: [] },
      ],
      runTool as unknown as JarvisClient['runTool'],
    );
    await expect(agent.handle('music off', () => {}, stop.signal)).rejects.toThrow();
    expect(runTool).toHaveBeenCalledOnce();
    expect(seen).toHaveLength(1);
    await agent.handle('hi', () => {});
    expect(seen[1]!.map((m) => [m.role, m.content])).toEqual([
      ['user', 'music off'],
      ['assistant', ''],
      ['tool', 'This had started when the reply ended. Its result is not known.'],
      ['tool', 'Not run: the user stopped this reply.'],
      ['assistant', '(The user stopped this reply, so the rest of that request is cancelled.)'],
      ['user', 'hi'],
    ]);
  });

  it('remembers what she had said when a reply was stopped halfway', async () => {
    const stop = new AbortController();
    const seen: string[][] = [];
    const agent = new Agent(
      () => ({
        id: 'fake',
        chat: vi.fn(),
        listModels: async () => [],
        converse: async ({ messages, signal, onText }) => {
          seen.push(messages.map((m) => m.content));
          if (seen.length > 1) return 'The harbour.';
          onText?.('A boat left ');
          stop.abort();
          signal?.throwIfAborted();
          return 'never';
        },
      }),
      { jarvis: {} as JarvisClient },
    );
    const shown: string[] = [];
    await expect(
      agent.handle(
        'a story',
        () => {},
        stop.signal,
        (soFar) => shown.push(soFar),
      ),
    ).rejects.toThrow();
    expect(shown).toEqual(['A boat left ']);
    await agent.handle('left where?', () => {});
    expect(seen[1]).toEqual([
      'a story',
      'A boat left\n\n(The user stopped this reply, so the rest of that request is cancelled.)',
      'left where?',
    ]);
  });

  it('says that no answer came instead of "Done." when Jarvis sends nothing', async () => {
    const seen: string[][] = [];
    const shown: string[] = [];
    const agent = new Agent(
      () => ({
        id: 'fake',
        chat: vi.fn(),
        listModels: async () => [],
        converse: async ({ messages, onText }) => {
          seen.push(messages.map((m) => m.content));
          if (seen.length > 1) return 'Reminder set for 18:00.';
          // What Jarvis wrote and took back is no answer either.
          onText?.('Let me set that');
          onText?.('');
          return '  ';
        },
      }),
      { jarvis: {} as JarvisClient },
    );
    const failed = agent.handle(
      'remind me to call mum at 6',
      () => {},
      undefined,
      (t) => shown.push(t),
    );
    await expect(failed).rejects.toThrow(NoAnswerError);
    await expect(failed).rejects.toThrow('No answer came back.');
    // The turn is not remembered, so the same message can be sent again.
    expect(await agent.handle('remind me to call mum at 6', () => {})).toBe(
      'Reminder set for 18:00.',
    );
    expect(seen[1]).toEqual(['remind me to call mum at 6']);
  });

  it('gives a fallback model that says nothing the same treatment', async () => {
    const { agent, seen } = setup(
      [
        { text: '', toolCalls: [] },
        { text: 'Hello.', toolCalls: [] },
      ],
      vi.fn(),
    );
    await expect(agent.handle('hi', () => {})).rejects.toThrow(NoAnswerError);
    expect(await agent.handle('hi', () => {})).toBe('Hello.');
    expect(seen[1]).toEqual([{ role: 'user', content: 'hi' }]);
  });

  it('still says "Done." when a tool ran and the model adds no words', async () => {
    const { agent } = setup(
      [
        { text: '', toolCalls: [call('stop_music')] },
        { text: '', toolCalls: [] },
      ],
      vi.fn(async () => 'Music stopped.'),
    );
    expect(await agent.handle('stop the music', () => {})).toBe('Done.');
  });

  it('starts afresh after forgetting the conversation', async () => {
    const { agent, seen } = setup([{ text: 'Hello.', toolCalls: [] }], vi.fn());
    expect(await agent.handle('one', () => {})).toBe('Hello.');
    agent.reset();
    await agent.handle('two', () => {});
    expect(seen[1]).toEqual([{ role: 'user', content: 'two' }]);
  });
});

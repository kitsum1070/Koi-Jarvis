/**
 * Jarvis as the buddy's brain. Replies come from the local Jarvis server's
 * agent, which runs the music, Voice Clip and start page tools itself, so the
 * buddy never runs a tool for this provider. Moods follow the server's live
 * tool events: working while a tool runs, thinking otherwise.
 */
import type { JarvisClient, JarvisEvent } from '../jarvis/client';
import type {
  ChatRequest,
  ChatResponse,
  ConverseProgress,
  ConverseRequest,
  Provider,
} from './types';

export class JarvisProvider implements Provider {
  readonly id = 'jarvis';

  constructor(
    private readonly client: JarvisClient,
    private readonly model: string,
  ) {}

  async converse(
    request: ConverseRequest,
    onProgress: (progress: ConverseProgress) => void,
  ): Promise<string> {
    let toolsRunning = 0;
    const onEvent = (event: JarvisEvent) => {
      if (event === 'tool_call_start') {
        toolsRunning++;
        onProgress('working');
      } else if (event === 'tool_call_end') {
        toolsRunning = Math.max(0, toolsRunning - 1);
        if (toolsRunning === 0) onProgress('thinking');
      }
    };
    const stopWatching = await this.client.watchEvents(onEvent);
    try {
      const messages = [
        { role: 'system' as const, content: request.system },
        ...request.messages.filter((m) => m.content.trim() !== ''),
      ];
      return await this.client.chat(messages, this.model, onEvent, request.signal, request.onText);
    } finally {
      stopWatching();
    }
  }

  /** Plain completion without buddy tools; Jarvis still decides on its own tools. */
  async chat(request: ChatRequest): Promise<ChatResponse> {
    const messages = [
      { role: 'system' as const, content: request.system },
      ...request.messages
        .filter((m) => m.role === 'user' || m.role === 'assistant')
        .map((m) => ({ role: m.role as 'user' | 'assistant', content: m.content })),
    ];
    const text = await this.client.chat(messages, this.model, undefined, request.signal);
    return { text, toolCalls: [] };
  }

  listModels(): Promise<string[]> {
    return this.client.listModels();
  }
}

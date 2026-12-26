import type { ChatMessage, ChatRequest, ChatResponse, Provider, ToolCall, ToolDef } from './types';

/** Ollama's native chat wire shape, the subset we use. */
interface OllamaMessage {
  role: 'system' | 'user' | 'assistant' | 'tool';
  content: string;
  tool_calls?: { function: { name: string; arguments: Record<string, unknown> } }[];
  tool_name?: string;
}

interface OllamaChatResponse {
  message: OllamaMessage;
  done: boolean;
}

export function toOllamaMessages(system: string, messages: ChatMessage[]): OllamaMessage[] {
  const out: OllamaMessage[] = [{ role: 'system', content: system }];
  for (const m of messages) {
    if (m.role === 'user') out.push({ role: 'user', content: m.content });
    else if (m.role === 'assistant') {
      const msg: OllamaMessage = { role: 'assistant', content: m.content };
      if (m.toolCalls?.length) {
        msg.tool_calls = m.toolCalls.map((c) => ({
          function: { name: c.name, arguments: c.args },
        }));
      }
      out.push(msg);
    } else out.push({ role: 'tool', content: m.content, tool_name: m.name });
  }
  return out;
}

export function toOllamaTools(tools: ToolDef[]) {
  return tools.map((t) => ({
    type: 'function',
    function: { name: t.name, description: t.description, parameters: t.parameters },
  }));
}

/** Ollama gives tool calls no id, so make stable ones per turn. */
export function fromOllamaToolCalls(message: OllamaMessage): ToolCall[] {
  return (message.tool_calls ?? []).map((c, i) => ({
    id: `ollama-${Date.now()}-${i}`,
    name: c.function.name,
    args: c.function.arguments ?? {},
  }));
}

export class OllamaProvider implements Provider {
  readonly id = 'ollama';

  constructor(
    private readonly baseUrl: string,
    private readonly model: string,
  ) {}

  async chat(request: ChatRequest): Promise<ChatResponse> {
    const res = await fetch(`${this.baseUrl}/api/chat`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      signal: request.signal,
      body: JSON.stringify({
        model: this.model,
        stream: false,
        think: request.think ?? false,
        messages: toOllamaMessages(request.system, request.messages),
        tools: request.tools.length ? toOllamaTools(request.tools) : undefined,
        options: { temperature: 0.2 },
      }),
    });
    if (!res.ok) throw new Error(`Ollama ${res.status}: ${await res.text()}`);
    const data = (await res.json()) as OllamaChatResponse;
    return { text: data.message.content ?? '', toolCalls: fromOllamaToolCalls(data.message) };
  }

  async listModels(): Promise<string[]> {
    const res = await fetch(`${this.baseUrl}/api/tags`);
    if (!res.ok) throw new Error(`Ollama ${res.status}`);
    const data = (await res.json()) as { models: { name: string }[] };
    return data.models.map((m) => m.name);
  }
}

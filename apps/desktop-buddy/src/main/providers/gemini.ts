import { GoogleGenAI, type Content, type FunctionDeclaration, type Part } from '@google/genai';
import type { ChatMessage, ChatRequest, ChatResponse, Provider, ToolDef } from './types';

export function toGeminiContents(messages: ChatMessage[]): Content[] {
  const out: Content[] = [];
  for (const m of messages) {
    if (m.role === 'user') {
      out.push({ role: 'user', parts: [{ text: m.content }] });
    } else if (m.role === 'assistant') {
      const parts: Part[] = [];
      if (m.content) parts.push({ text: m.content });
      for (const c of m.toolCalls ?? [])
        parts.push({ functionCall: { name: c.name, args: c.args } });
      if (parts.length) out.push({ role: 'model', parts });
    } else {
      const part: Part = {
        functionResponse: {
          name: m.name,
          response: m.isError ? { error: m.content } : { result: m.content },
        },
      };
      // Consecutive tool results belong in one user turn.
      const last = out[out.length - 1];
      if (last?.role === 'user' && last.parts?.some((p) => p.functionResponse)) {
        last.parts.push(part);
      } else {
        out.push({ role: 'user', parts: [part] });
      }
    }
  }
  return out;
}

export function toGeminiTools(tools: ToolDef[]): FunctionDeclaration[] {
  return tools.map((t) => ({
    name: t.name,
    description: t.description,
    parametersJsonSchema: t.parameters,
  }));
}

export class GeminiProvider implements Provider {
  readonly id = 'gemini';
  private readonly ai: GoogleGenAI;

  constructor(
    apiKey: string,
    private readonly model: string,
  ) {
    this.ai = new GoogleGenAI({ apiKey });
  }

  async chat(request: ChatRequest): Promise<ChatResponse> {
    const res = await this.ai.models.generateContent({
      model: this.model,
      contents: toGeminiContents(request.messages),
      config: {
        systemInstruction: request.system,
        temperature: 0.2,
        abortSignal: request.signal,
        tools: request.tools.length
          ? [{ functionDeclarations: toGeminiTools(request.tools) }]
          : undefined,
      },
    });
    const calls = (res.functionCalls ?? []).map((c, i) => ({
      id: c.id ?? `gemini-${Date.now()}-${i}`,
      name: c.name ?? '',
      args: (c.args ?? {}) as Record<string, unknown>,
    }));
    return { text: res.text ?? '', toolCalls: calls };
  }

  async listModels(): Promise<string[]> {
    const names: string[] = [];
    const pager = await this.ai.models.list({ config: { pageSize: 100 } });
    for await (const m of pager) {
      const name = m.name?.replace(/^models\//, '');
      if (name && /gemini/i.test(name)) names.push(name);
    }
    return names.sort();
  }
}

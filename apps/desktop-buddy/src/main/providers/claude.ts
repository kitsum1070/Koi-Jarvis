import Anthropic from '@anthropic-ai/sdk';
import type { ChatMessage, ChatRequest, ChatResponse, Provider, ToolCall, ToolDef } from './types';

type ContentBlockParam = Anthropic.Beta.BetaContentBlockParam;
type MessageParam = Anthropic.Beta.BetaMessageParam;
type ToolResultParam = Anthropic.Beta.BetaToolResultBlockParam;

/**
 * Beta header that gates the `fallbacks: 'default'` form of server-side
 * refusal fallback. The array form uses a different header; do not mix them.
 */
const FALLBACK_BETA = 'server-side-fallback-2026-07-01';

/** Thinking counts toward this even though its text is not returned. */
const MAX_TOKENS = 2048;

const DROPPED_BEFORE_FALLBACK = new Set(['thinking', 'redacted_thinking', 'tool_use']);

function isClaudeRaw(raw: unknown): raw is { provider: 'claude'; content: ContentBlockParam[] } {
  return (
    typeof raw === 'object' &&
    raw !== null &&
    (raw as { provider?: unknown }).provider === 'claude' &&
    Array.isArray((raw as { content?: unknown }).content)
  );
}

/**
 * Blocks that may be echoed back to the API. After a mid-output server-side
 * fallback the thinking and tool_use blocks that precede the final `fallback`
 * block belong to the model that declined and must not be replayed; text and
 * everything after the boundary echo normally. Without a fallback block the
 * content is returned untouched, thinking blocks included.
 */
export function replayableContent<T extends { type: string }>(content: T[]): T[] {
  const boundary = content.findLastIndex((b) => b.type === 'fallback');
  if (boundary < 0) return content;
  return content.filter((b, i) => i > boundary || !DROPPED_BEFORE_FALLBACK.has(b.type));
}

function assistantBlocksFromMessage(
  m: Extract<ChatMessage, { role: 'assistant' }>,
): ContentBlockParam[] {
  const blocks: ContentBlockParam[] = [];
  if (m.content) blocks.push({ type: 'text', text: m.content });
  for (const c of m.toolCalls ?? [])
    blocks.push({ type: 'tool_use', id: c.id, name: c.name, input: c.args });
  return blocks;
}

export function toClaudeMessages(messages: ChatMessage[]): MessageParam[] {
  const out: MessageParam[] = [];
  for (const m of messages) {
    if (m.role === 'user') {
      out.push({ role: 'user', content: m.content });
    } else if (m.role === 'assistant') {
      // A turn this provider produced is replayed verbatim so thinking blocks
      // keep their signatures; turns from other providers are rebuilt.
      const blocks = isClaudeRaw(m.raw)
        ? replayableContent(m.raw.content)
        : assistantBlocksFromMessage(m);
      if (blocks.length) out.push({ role: 'assistant', content: blocks });
    } else {
      const block: ToolResultParam = {
        type: 'tool_result',
        tool_use_id: m.toolCallId,
        content: m.content,
        ...(m.isError ? { is_error: true } : {}),
      };
      // Consecutive tool results belong in one user turn.
      const last = out[out.length - 1];
      if (
        last?.role === 'user' &&
        Array.isArray(last.content) &&
        last.content.some((b) => b.type === 'tool_result')
      ) {
        last.content.push(block);
      } else {
        out.push({ role: 'user', content: [block] });
      }
    }
  }
  return out;
}

export function toClaudeTools(tools: ToolDef[]): Anthropic.Beta.BetaTool[] {
  return tools.map((t) => ({
    name: t.name,
    description: t.description,
    // Strict mode guarantees schema-valid arguments; it needs
    // additionalProperties: false on the object and an explicit required list.
    strict: true,
    input_schema: {
      type: 'object',
      properties: t.parameters.properties,
      required: t.parameters.required ?? [],
      additionalProperties: false,
    },
  }));
}

function toToolCall(block: Anthropic.Beta.BetaToolUseBlock): ToolCall {
  const input = block.input;
  const args =
    typeof input === 'object' && input !== null ? (input as Record<string, unknown>) : {};
  return { id: block.id, name: block.name, args };
}

export class ClaudeProvider implements Provider {
  readonly id = 'claude';
  private readonly client: Anthropic;

  constructor(
    apiKey: string,
    private readonly model: string,
  ) {
    this.client = new Anthropic({ apiKey });
  }

  async chat(request: ChatRequest): Promise<ChatResponse> {
    let response: Anthropic.Beta.BetaMessage;
    try {
      response = await this.client.beta.messages.create(
        {
          model: this.model,
          max_tokens: MAX_TOKENS,
          // Server-side refusal fallback: a classifier decline is re-run on the
          // model Anthropic recommends for that category inside the same call.
          betas: [FALLBACK_BETA],
          fallbacks: 'default',
          // Thinking is adaptive and always on for current models, so `thinking`
          // is omitted and effort is the lever; routing a command needs little.
          // Forced tool_choice is rejected on these models, so it is left at auto.
          output_config: { effort: 'low' },
          system: request.system,
          tools: request.tools.length ? toClaudeTools(request.tools) : undefined,
          messages: toClaudeMessages(request.messages),
        },
        { signal: request.signal },
      );
    } catch (err) {
      if (err instanceof Anthropic.AuthenticationError)
        throw new Error('Claude API key was rejected');
      throw err;
    }

    // Branch on stop_reason before reading content: a refusal arrives as a
    // normal 200 and may carry partial output that must not be used.
    if (response.stop_reason === 'refusal') {
      const details = response.stop_details;
      const why = details?.explanation ?? details?.category ?? 'no reason given';
      throw new Error(`Claude declined the request: ${why}`);
    }

    // On max_tokens the reply is truncated but whatever came back is still returned.
    const served = replayableContent(response.content);
    const text = served
      .filter((b): b is Anthropic.Beta.BetaTextBlock => b.type === 'text')
      .map((b) => b.text)
      .join('');
    const toolCalls = served
      .filter((b): b is Anthropic.Beta.BetaToolUseBlock => b.type === 'tool_use')
      .map(toToolCall);

    return { text, toolCalls, raw: { provider: this.id, content: response.content } };
  }

  async listModels(): Promise<string[]> {
    const models: Anthropic.ModelInfo[] = [];
    for await (const m of this.client.models.list({ limit: 100 })) models.push(m);
    models.sort((a, b) => b.created_at.localeCompare(a.created_at));
    return models.map((m) => m.id);
  }
}

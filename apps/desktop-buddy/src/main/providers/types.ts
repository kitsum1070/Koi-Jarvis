/**
 * The provider-neutral chat shape. Every backend (Ollama, Gemini, Claude)
 * converts to and from this, so the agent loop never sees SDK types.
 */

export type JsonSchema = {
  type: 'object';
  properties: Record<string, { type: string; description?: string; enum?: string[] }>;
  required?: string[];
  additionalProperties?: boolean;
};

export interface ToolDef {
  name: string;
  description: string;
  parameters: JsonSchema;
}

export interface ToolCall {
  id: string;
  name: string;
  args: Record<string, unknown>;
}

export interface UserMessage {
  role: 'user';
  content: string;
}

export interface AssistantMessage {
  role: 'assistant';
  content: string;
  toolCalls?: ToolCall[];
  /**
   * The provider's own content blocks for this turn, when it needs them
   * replayed verbatim (Claude keeps thinking blocks here). Only the provider
   * that produced it reads it; others ignore it.
   */
  raw?: { provider: string; content: unknown };
}

export interface ToolMessage {
  role: 'tool';
  toolCallId: string;
  name: string;
  content: string;
  isError?: boolean;
}

export type ChatMessage = UserMessage | AssistantMessage | ToolMessage;

export interface ChatRequest {
  system: string;
  messages: ChatMessage[];
  tools: ToolDef[];
  /** Hint for backends that expose a thinking switch; routing work wants it off. */
  think?: boolean;
  /** Aborted when the user stops the reply. */
  signal?: AbortSignal;
}

export interface ChatResponse {
  text: string;
  toolCalls: ToolCall[];
  raw?: AssistantMessage['raw'];
}

/** Progress reported while a backend that runs its own tools is working. */
export type ConverseProgress = 'thinking' | 'working';

export interface ConverseRequest {
  system: string;
  /** Plain user and assistant turns, oldest first, ending with the new message. */
  messages: { role: 'user' | 'assistant'; content: string }[];
  /** Aborted when the user stops the reply. */
  signal?: AbortSignal;
  /** Hears the text so far while it is written; empty when it is taken back. */
  onText?: (text: string) => void;
}

export interface Provider {
  readonly id: string;
  chat(request: ChatRequest): Promise<ChatResponse>;
  /** Model ids the backend currently offers, for the settings dropdown. */
  listModels(): Promise<string[]>;
  /**
   * Present on backends that run tools themselves (Jarvis). The buddy then
   * sends the conversation and never runs a tool locally.
   */
  converse?(
    request: ConverseRequest,
    onProgress: (progress: ConverseProgress) => void,
  ): Promise<string>;
}

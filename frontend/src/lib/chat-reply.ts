import type { ChatMessage, ToolCallInfo } from '../types';
import type { RequestDocument } from './chat-documents';
import { serializeToolCallArguments } from './tool-call';

/** Long tool texts are cut, so that a chat stays quick to save and to open. */
export const TOOL_TEXT_LIMIT = 2000;

/** The most tokens the local model can hold, prompt and reply together. */
export const REPLY_TOKENS_MAX = 16384;

export interface RequestMessage {
  role: string;
  content: string;
  /** Base64 pictures sent with a user message. */
  images?: string[];
  /** Files sent with a user message, as Jarvis read them. */
  documents?: RequestDocument[];
  name?: string;
  tool_call_id?: string;
  tool_calls?: Array<{ id: string; type: 'function'; function: { name: string; arguments: string } }>;
}

// Written for the model. Without them it takes the request before an unfinished
// reply as still open, and carries it out along with the next message.
const STOPPED_NOTE = '(The user stopped this reply, so the rest of that request is cancelled.)';
const FAILED_NOTE = '(This reply failed before it finished.)';
const UNFINISHED_NOTE = '(This reply was cut off before it finished, so the rest of that request is cancelled.)';
// What a picture sent without any words asks.
const PICTURE_QUESTION = 'What does this show?';
// And a file. The server lets no tool act on these words alone.
const FILE_QUESTION = 'Summarise this.';
const RESULT_UNKNOWN = 'This had started when the reply ended. Its result is not known.';

/** A reply that is about to be written. It counts as unfinished until it ends. */
export function newReply(id: string, isResearch = false): ChatMessage {
  return {
    id,
    role: 'assistant',
    content: '',
    timestamp: Date.now(),
    outcome: { kind: 'unfinished' },
    ...(isResearch && { isResearch }),
  };
}

function validArguments(text: string): string {
  try {
    const parsed: unknown = JSON.parse(text);
    return typeof parsed === 'object' && parsed !== null && !Array.isArray(parsed) ? text : '{}';
  } catch {
    return '{}';
  }
}

/** An unfinished reply as the model should see it: what its tools did, then how it ended. */
function unfinishedReply(message: ChatMessage): RequestMessage[] {
  const calls = message.toolCalls ?? [];
  const steps: RequestMessage[] = calls.length === 0 ? [] : [
    {
      role: 'assistant',
      content: '',
      tool_calls: calls.map((call) => ({
        id: call.id,
        type: 'function',
        function: { name: call.tool, arguments: validArguments(call.arguments) },
      })),
    },
    ...calls.map((call) => ({
      role: 'tool',
      name: call.tool,
      tool_call_id: call.id,
      content: call.status === 'running' ? RESULT_UNKNOWN : call.result ?? '',
    })),
  ];
  const kind = message.outcome?.kind;
  const said = kind === 'error' ? '' : message.content.trim();
  const note = kind === 'error' ? FAILED_NOTE : kind === 'stopped' ? STOPPED_NOTE : UNFINISHED_NOTE;
  return [...steps, { role: 'assistant', content: said ? `${said}\n\n${note}` : note }];
}

/** A message sent with pictures or files. Without the notes, the model makes up what it can no longer see. */
function attachedMessage(message: ChatMessage, images: string[], documents: RequestDocument[]): RequestMessage {
  const missingPictures = (message.pictureCount ?? 0) - images.length;
  // A message's files go together or not at all.
  const missingFiles = documents.length ? [] : message.documentNames ?? [];
  const question = images.length ? PICTURE_QUESTION : documents.length ? FILE_QUESTION : '';
  const notes = [
    missingPictures > 0 ? `(Pictures the user sent here: ${missingPictures}. You can no longer see them.)` : '',
    missingFiles.length ? `(Files the user attached here: ${missingFiles.join(', ')}. You can no longer read them.)` : '',
  ];
  return {
    role: message.role,
    content: [message.content.trim() ? message.content : question, ...notes].filter(Boolean).join('\n\n'),
    ...(images.length ? { images } : {}),
    ...(documents.length ? { documents } : {}),
  };
}

/**
 * The messages a new request sends along, with their `pictures` and `documents`
 * by message ID. The text of a failed reply stays out: Jarvis did not say it.
 */
export function requestMessages(
  messages: ReadonlyArray<ChatMessage>,
  pictures: ReadonlyMap<string, string[]> = new Map(),
  documents: ReadonlyMap<string, RequestDocument[]> = new Map(),
): RequestMessage[] {
  return messages.flatMap((message): RequestMessage[] => {
    if (message.role === 'assistant' && message.outcome) return unfinishedReply(message);
    if (message.pictureCount || message.documentNames?.length) {
      return [attachedMessage(message, pictures.get(message.id) ?? [], documents.get(message.id) ?? [])];
    }
    return message.content.trim() ? [{ role: message.role, content: message.content }] : [];
  });
}

export interface ResearchRequest {
  query: string;
  model: string;
  /** What was said before, latest last. */
  history: Array<{ role: string; content: string }>;
}

/** How many earlier messages a research question takes along. */
const RESEARCH_HISTORY = 6;

/** A research request for the last of *messages*. Research has its own tools, so other tools' steps stay out. */
export function researchRequest(messages: ReadonlyArray<ChatMessage>, model: string): ResearchRequest {
  const history = requestMessages(messages.slice(0, -1))
    .filter((message) => message.role !== 'tool' && message.content !== '')
    .map(({ role, content }) => ({ role, content }))
    .slice(-RESEARCH_HISTORY);
  return { query: messages[messages.length - 1]?.content ?? '', model, history };
}

/** The reply settings a request carries. What the user has not chosen is left to the server. */
export function requestReplySettings(settings: { temperature: number | null; maxTokens: number | null }): {
  temperature?: number;
  max_tokens?: number;
} {
  return {
    ...(settings.temperature === null ? {} : { temperature: settings.temperature }),
    ...(settings.maxTokens === null ? {} : { max_tokens: settings.maxTokens }),
  };
}

function clipped(text: string): string {
  return text.length > TOOL_TEXT_LIMIT ? `${text.slice(0, TOOL_TEXT_LIMIT)}…` : text;
}

/** The card for a tool that has just started. */
export function startedToolCall(data: Record<string, unknown>, fallbackId: string): ToolCallInfo {
  return {
    id: typeof data.id === 'string' && data.id ? data.id : fallbackId,
    tool: String(data.tool ?? ''),
    arguments: clipped(serializeToolCallArguments(data.arguments)),
    status: 'running',
  };
}

/** The cards after a tool has finished. Tools may run together, so the call is found by its id when it has one. */
export function withFinishedToolCall(calls: ReadonlyArray<ToolCallInfo>, data: Record<string, unknown>): ToolCallInfo[] {
  const index = calls.findIndex((call) =>
    call.status === 'running' && (typeof data.id === 'string' ? call.id === data.id : call.tool === data.tool));
  return calls.map((call, i) => (i !== index ? call : {
    ...call,
    status: data.success ? 'success' : 'error',
    latency: typeof data.latency === 'number' ? data.latency : undefined,
    result: clipped(typeof data.result === 'string' ? data.result : serializeToolCallArguments(data.result)),
  }));
}

/** The reason in a chunk that reports a failed reply, or null for any other chunk. */
export function chunkFailure(data: { error?: { message?: unknown } | null }): string | null {
  if (!data.error) return null;
  return typeof data.error.message === 'string' && data.error.message ? data.error.message : 'No reason was given.';
}

/** The text of a reply so far. A preview can still be taken back or replaced. */
export interface ReplyText {
  text: string;
  preview: boolean;
}

export const NO_REPLY_TEXT: ReplyText = { text: '', preview: false };

/** The reply after an event about its text while it is being written; null for other events. */
export function withReplyPreview(reply: ReplyText, event: string | undefined, data: Record<string, unknown>): ReplyText | null {
  if (event === 'reply_withdrawn') return { text: '', preview: true };
  if (event !== 'reply_text') return null;
  return { text: reply.text + String(data.text ?? ''), preview: true };
}

/** The reply after a piece of its final text, which replaces a preview. */
export function withReplyText(reply: ReplyText, piece: string): ReplyText {
  return { text: reply.preview ? piece : reply.text + piece, preview: false };
}

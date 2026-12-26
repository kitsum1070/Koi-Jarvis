import type { ResearchEvent, SSEEvent } from '../types';
import { getBase, authHeaders } from './api';
import { readSseLines } from './sse-reader';
import type { RequestMessage, ResearchRequest } from './chat-reply';

export interface ChatRequest {
  model: string;
  messages: RequestMessage[];
  stream: true;
  temperature?: number;
  max_tokens?: number;
  memory_context?: boolean;
  /** The chat this request is from, so that deleting the chat removes the request's trace. */
  chat_id?: string;
  /** Send the reply's text while it is still being written; see withReplyText. */
  preview?: boolean;
}

export async function* streamChat(
  request: ChatRequest,
  signal?: AbortSignal,
): AsyncGenerator<SSEEvent> {
  const base = getBase();
  const response = await fetch(`${base}/v1/chat/completions`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(request),
    signal,
  });

  if (!response.ok) {
    const { detail } = await response.json().catch(() => ({}));
    throw new Error(typeof detail === 'string' ? detail : `Chat request failed: ${response.status}`);
  }

  for await (const { event, data } of readSseLines(response.body!)) {
    if (data === '[DONE]') return;
    yield { event, data };
  }
}

export async function* streamResearch(
  request: ResearchRequest,
  signal?: AbortSignal,
): AsyncGenerator<ResearchEvent> {
  // /api/research is mounted at the server root — strip any trailing /v1
  // from the base so configurations like "http://host:8000/v1" still resolve.
  const base = getBase().replace(/\/v1\/?$/, '');
  const response = await fetch(`${base}/api/research`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(request),
    signal,
  });

  if (!response.ok) {
    throw new Error(`Research request failed: ${response.status}`);
  }

  for await (const { data } of readSseLines(response.body!)) {
    if (data === '[DONE]') return;
    try {
      const parsed = JSON.parse(data) as ResearchEvent;
      yield parsed;
      if (parsed.type === 'done') return;
    } catch {
      // skip malformed chunks
    }
  }
}

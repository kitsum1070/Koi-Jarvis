import type { ConversationStore } from '../types';
import { allChats } from './chats';
import { oldCopyText } from './old-chats';

export function emptyConversationStore(): ConversationStore {
  return { version: 1, conversations: {}, activeId: null };
}

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function timestamp(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 8.64e15;
}

function optionalFields(value: Record<string, unknown>, strings: string[], numbers: string[] = []): boolean {
  return strings.every((key) => value[key] === undefined || typeof value[key] === 'string') &&
    numbers.every((key) => value[key] === undefined || (typeof value[key] === 'number' && Number.isFinite(value[key])));
}

function validMessageDetails(message: Record<string, unknown>): boolean {
  const { toolCalls, researchTraces, researchSources, outcome, usage, telemetry, audio, isResearch, pictureCount, documentNames } = message;
  if (pictureCount !== undefined && (!Number.isInteger(pictureCount) || (pictureCount as number) < 0)) return false;
  if (documentNames !== undefined && (!Array.isArray(documentNames) || documentNames.some((name) => typeof name !== 'string'))) return false;
  if (isResearch !== undefined && typeof isResearch !== 'boolean') return false;
  if (toolCalls !== undefined && (!Array.isArray(toolCalls) || toolCalls.some((call) =>
    !record(call) || typeof call.id !== 'string' || typeof call.tool !== 'string' ||
    typeof call.arguments !== 'string' || !['running', 'success', 'error'].includes(String(call.status)) ||
    !optionalFields(call, ['result'], ['latency'])))) return false;
  if (researchTraces !== undefined && (!Array.isArray(researchTraces) || researchTraces.some((trace) => {
    if (!record(trace) || typeof trace.id !== 'string' || typeof trace.query !== 'string' ||
      !['pending', 'complete'].includes(String(trace.status)) || !optionalFields(trace, ['person'], ['numHits'])) return true;
    if (trace.topTitles !== undefined && (!Array.isArray(trace.topTitles) || trace.topTitles.some((title) => typeof title !== 'string'))) return true;
    const range = trace.timeRange;
    return range !== undefined && typeof range !== 'string' && (!record(range) || !optionalFields(range, ['start', 'end']));
  }))) return false;
  if (researchSources !== undefined && (!Array.isArray(researchSources) || researchSources.some((source) =>
    !record(source) || typeof source.ref !== 'number' || !Number.isFinite(source.ref) ||
    !optionalFields(source, ['title', 'sender', 'date', 'url'])))) return false;
  if (outcome !== undefined && (!record(outcome) || !['stopped', 'error', 'unfinished'].includes(String(outcome.kind)) || !optionalFields(outcome, ['detail']))) return false;
  if (usage !== undefined && (!record(usage) || !['prompt_tokens', 'completion_tokens', 'total_tokens'].every((key) =>
    typeof usage[key] === 'number' && Number.isFinite(usage[key])))) return false;
  if (telemetry !== undefined && (!record(telemetry) || !optionalFields(telemetry,
    ['engine', 'model_id', 'complexity_tier'], ['tokens_per_sec', 'ttft_ms', 'total_ms', 'complexity_score', 'suggested_max_tokens']))) return false;
  return audio === undefined || (record(audio) && typeof audio.url === 'string');
}

/** Validate the entire file before it can replace the chats there are. */
export function parseConversationFile(text: string): ConversationStore {
  let data: unknown;
  try { data = JSON.parse(text); } catch { throw new Error('This file is not valid JSON.'); }
  if (!record(data) || data.version !== 1 || !record(data.conversations)) {
    throw new Error('Choose a file with chats that was exported from Jarvis.');
  }
  for (const [id, conversation] of Object.entries(data.conversations)) {
    if (!id || !record(conversation) || conversation.id !== id ||
      typeof conversation.title !== 'string' || typeof conversation.model !== 'string' ||
      !timestamp(conversation.createdAt) || !timestamp(conversation.updatedAt) ||
      !Array.isArray(conversation.messages)) {
      throw new Error('A chat in this file has an invalid format or ID.');
    }
    const messageIds = new Set<string>();
    for (const message of conversation.messages) {
      if (!record(message) || typeof message.id !== 'string' || !message.id ||
        messageIds.has(message.id) || (message.role !== 'user' && message.role !== 'assistant') ||
        typeof message.content !== 'string' || !timestamp(message.timestamp) || !validMessageDetails(message)) {
        throw new Error('A message in this file has an invalid format or ID.');
      }
      messageIds.add(message.id);
    }
  }
  if (data.activeId !== null && (typeof data.activeId !== 'string' ||
    !Object.prototype.hasOwnProperty.call(data.conversations, data.activeId))) {
    throw new Error('The active chat in this file could not be found.');
  }
  return data as unknown as ConversationStore;
}

function download(text: string, name: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = `${name}-${new Date().toISOString().slice(0, 10)}.json`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Saves every chat Jarvis keeps as one file. Rejects if Jarvis is not answering. */
export async function exportChats(): Promise<void> {
  download(JSON.stringify(await allChats(), null, 2), 'jarvis-chats');
}

/** Saves the copy this browser kept before, exactly as it is. */
export function exportOldCopy(): void {
  download(oldCopyText(), 'jarvis-older-browser-chats');
}

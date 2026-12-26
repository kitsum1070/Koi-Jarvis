/**
 * The conversation loop.
 *
 * With Jarvis as the brain, the buddy sends the conversation and Jarvis runs
 * any tools itself; moods follow its progress. With a fallback model, the
 * buddy runs the classic loop: send the history, run the tools the model asks
 * for (in Jarvis), feed the results back, and stop when it answers in words.
 */
import type { BuddyMood } from '@shared/types';
import type { ChatMessage, Provider } from './providers/types';
import { executeTool, TOOLS, type ToolContext } from './tools/registry';

const STYLE = `Style: one or two short, warm sentences in plain text. No markdown, no lists, no emoji.`;

// Jarvis adds its own identity and rules ahead of this, so this only sets the
// voice and the bubble's limits; it must not contradict who is answering.
export const JARVIS_PROMPT = `In this chat you appear as Koi, the small pixel-art character on the user's Windows desktop. Speak as Koi, but you are still Jarvis, with all of Jarvis's tools and rules.
When the user asks for something a tool can do, use the tool right away; do not ask for confirmation. If the user says only "bg music" or "music", play the usual background music.
After a tool runs, tell the user what happened in one short sentence based on the tool result.
Your reply appears in a small speech bubble: plain text, up to three short sentences, with no markdown, lists or emoji. Give more detail only when the user asks for it.`;

export const SYSTEM_PROMPT = `You are Koi, a tiny pixel-art buddy living on the user's Windows desktop.
You can run tools: add a link to the user's start page, start or stop the voice clip dictation server, play background music from YouTube, change its volume, and stop music.
Decide if the message is a command for a tool or just chat. When it is a command, call the tool right away; do not ask for confirmation. If the user says only "bg music" or "music", play the default background music. If the message contains a web address and words like add, save or start page, add it to the start page.
When it is chat, answer directly.
After a tool runs, tell the user what happened in one short sentence based on the tool result.
${STYLE}`;

// The same words as the dashboard's (chat-reply.ts there). Without them the model takes the
// stopped request as still open, and carries it out along with the next message.
const STOPPED_NOTE = '(The user stopped this reply, so the rest of that request is cancelled.)';
const RESULT_UNKNOWN = 'This had started when the reply ended. Its result is not known.';
const NOT_RUN = 'Not run: the user stopped this reply.';

/**
 * The brain answered with nothing at all. The turn counts as failed, so the user gets the
 * message back and can send it again, instead of being told that something was done.
 */
export class NoAnswerError extends Error {
  constructor() {
    super('No answer came back.');
    this.name = 'NoAnswerError';
  }
}

const MAX_TOOL_ROUNDS = 4;
const MAX_HISTORY = 24;

export function trimHistory(history: ChatMessage[], max = MAX_HISTORY): ChatMessage[] {
  if (history.length <= max) return history;
  let start = history.length - max;
  // Never start mid-exchange: the first kept message must be from the user.
  while (start < history.length && history[start]?.role !== 'user') start++;
  return history.slice(start);
}

/** User and assistant words only, for a backend that keeps its own tool transcript. */
export function plainTurns(
  history: ChatMessage[],
): { role: 'user' | 'assistant'; content: string }[] {
  return history
    .filter(
      (m): m is Extract<ChatMessage, { role: 'user' | 'assistant' }> =>
        (m.role === 'user' || m.role === 'assistant') && m.content.trim() !== '',
    )
    .map((m) => ({ role: m.role, content: m.content }));
}

export class Agent {
  private history: ChatMessage[] = [];
  private replies = 0;

  constructor(
    private readonly provider: () => Provider,
    private readonly ctx: ToolContext,
  ) {}

  /** Whether a reply is being made. */
  get working(): boolean {
    return this.replies > 0;
  }

  reset(): void {
    this.history = [];
  }

  /**
   * Answers `text`. Aborting `signal` stops the reply, and this then rejects. `onText` hears
   * the reply while it is written, from a brain that can show it; see ConverseRequest.
   */
  async handle(
    text: string,
    onMood: (mood: BuddyMood) => void,
    signal?: AbortSignal,
    onText?: (text: string) => void,
  ): Promise<string> {
    const before = this.history;
    const turn = [...before];
    this.history = turn;
    let written = '';
    this.replies += 1;
    try {
      return await this.answer(text, onMood, signal, (soFar) => {
        written = soFar;
        onText?.(soFar);
      });
    } catch (e) {
      // After a reset meanwhile there is nothing to go back to.
      if (this.history !== turn) throw e;
      if (signal?.aborted && turn.length > before.length) {
        // What she had said by then stays known, as the user may ask about it.
        const said = written.trim();
        turn.push({
          role: 'assistant',
          content: said ? `${said}\n\n${STOPPED_NOTE}` : STOPPED_NOTE,
        });
        this.history = trimHistory(turn);
      } else {
        // A failed turn is not remembered: the user gets the message back and may send it again.
        this.history = before;
      }
      throw e;
    } finally {
      this.replies -= 1;
    }
  }

  private async answer(
    text: string,
    onMood: (mood: BuddyMood) => void,
    signal: AbortSignal | undefined,
    onText: (text: string) => void,
  ): Promise<string> {
    const provider = this.provider();
    this.history.push({ role: 'user', content: text });
    onMood('thinking');

    if (provider.converse) {
      const reply = await provider.converse(
        { system: JARVIS_PROMPT, messages: plainTurns(this.history), signal, onText },
        onMood,
      );
      if (!reply.trim()) throw new NoAnswerError();
      this.history.push({ role: 'assistant', content: reply });
      this.history = trimHistory(this.history);
      return reply.trim();
    }

    for (let round = 0; round <= MAX_TOOL_ROUNDS; round++) {
      const res = await provider.chat({
        system: SYSTEM_PROMPT,
        messages: this.history,
        tools: TOOLS,
        think: false,
        signal,
      });
      this.history.push({
        role: 'assistant',
        content: res.text,
        toolCalls: res.toolCalls.length ? res.toolCalls : undefined,
        raw: res.raw,
      });
      if (res.toolCalls.length === 0) {
        // After a tool ran, no words still means that it was done.
        if (!res.text.trim() && round === 0) throw new NoAnswerError();
        this.history = trimHistory(this.history);
        return res.text.trim() || 'Done.';
      }
      onMood('working');
      for (const call of res.toolCalls) {
        let content: string;
        let isError = false;
        try {
          // Every call needs a result in the history, also one that was never made.
          content = signal?.aborted
            ? NOT_RUN
            : await executeTool(call.name, call.args, this.ctx, signal);
        } catch (e) {
          content = signal?.aborted
            ? RESULT_UNKNOWN
            : `Error: ${e instanceof Error ? e.message : String(e)}`;
          isError = true;
        }
        this.history.push({ role: 'tool', toolCallId: call.id, name: call.name, content, isError });
      }
      signal?.throwIfAborted();
      onMood('thinking');
    }
    this.history = trimHistory(this.history);
    return 'I ran out of steps before finishing that.';
  }
}

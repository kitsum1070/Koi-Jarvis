import { describe, expect, it } from 'vitest';
import type { ChatMessage, ToolCallInfo } from '../types';
import {
  NO_REPLY_TEXT,
  TOOL_TEXT_LIMIT,
  chunkFailure,
  newReply,
  requestMessages,
  requestReplySettings,
  researchRequest,
  startedToolCall,
  withFinishedToolCall,
  withReplyPreview,
  withReplyText,
} from './chat-reply';

function message(role: ChatMessage['role'], content: string, extra: Partial<ChatMessage> = {}): ChatMessage {
  return { id: content, role, content, timestamp: 0, ...extra };
}

describe('what a request carries', () => {
  it('says how an unfinished reply ended, without the text of a failed one', () => {
    expect(requestMessages([
      message('user', 'one'),
      message('assistant', 'half an answer', { outcome: { kind: 'error', detail: 'crashed' } }),
      message('user', 'two'),
      message('assistant', ' '),
      message('user', 'three'),
      message('assistant', 'As I was', { outcome: { kind: 'stopped' } }),
      message('user', 'four'),
      message('assistant', '', { outcome: { kind: 'stopped' } }),
    ])).toEqual([
      { role: 'user', content: 'one' },
      { role: 'assistant', content: '(This reply failed before it finished.)' },
      { role: 'user', content: 'two' },
      { role: 'user', content: 'three' },
      { role: 'assistant', content: 'As I was\n\n(The user stopped this reply, so the rest of that request is cancelled.)' },
      { role: 'user', content: 'four' },
      { role: 'assistant', content: '(The user stopped this reply, so the rest of that request is cancelled.)' },
    ]);
  });

  it('says that a reply was cut off when the page closed, and what it said until then', () => {
    expect(newReply('r')).toMatchObject({ id: 'r', role: 'assistant', content: '', outcome: { kind: 'unfinished' } });
    const [cut] = requestMessages([{ ...newReply('r'), content: 'The first half' }]);
    expect(cut.content).toBe('The first half\n\n(This reply was cut off before it finished, so the rest of that request is cancelled.)');
  });

  it('includes what the tools of an unfinished reply did', () => {
    const toolCalls: ToolCallInfo[] = [
      { id: 'a', tool: 'list_add', arguments: '{"title":"milk"}', status: 'success', result: 'Added.' },
      { id: 'b', tool: 'write', arguments: '{"text":"cut of…', status: 'running' },
    ];
    const [asked, ...rest] = requestMessages([message('assistant', '', { toolCalls, outcome: { kind: 'stopped' } })]);
    expect(asked.tool_calls?.map((call) => call.function)).toEqual([
      { name: 'list_add', arguments: '{"title":"milk"}' },
      { name: 'write', arguments: '{}' },
    ]);
    expect(rest.map(({ role, tool_call_id, content }) => [role, tool_call_id, content])).toEqual([
      ['tool', 'a', 'Added.'],
      ['tool', 'b', 'This had started when the reply ended. Its result is not known.'],
      ['assistant', undefined, expect.stringContaining('stopped')],
    ]);
  });

  it('sends finished replies as plain text', () => {
    const toolCalls: ToolCallInfo[] = [{ id: 'a', tool: 't', arguments: '{}', status: 'success' }];
    expect(requestMessages([message('assistant', 'Done.', { toolCalls })])).toEqual([{ role: 'assistant', content: 'Done.' }]);
  });

  it('sends a reply setting only when it was chosen', () => {
    expect(requestReplySettings({ temperature: null, maxTokens: null })).toEqual({});
    expect(requestReplySettings({ temperature: 0, maxTokens: null })).toEqual({ temperature: 0 });
    expect(requestReplySettings({ temperature: 1.9, maxTokens: 9000 })).toEqual({ temperature: 1.9, max_tokens: 9000 });
  });
});

describe('messages with pictures', () => {
  const chat = [
    message('user', 'what is this', { pictureCount: 2 }),
    message('assistant', 'A slide.'),
    message('user', '', { id: 'latest', pictureCount: 1 }),
  ];

  it('carry them, and ask about one sent without words', () => {
    const pictures = new Map([['what is this', ['a', 'b']], ['latest', ['c']]]);
    expect(requestMessages(chat, pictures)).toEqual([
      { role: 'user', content: 'what is this', images: ['a', 'b'] },
      { role: 'assistant', content: 'A slide.' },
      { role: 'user', content: 'What does this show?', images: ['c'] },
    ]);
  });

  it('say so when the model cannot see them any more', () => {
    const [first, , latest] = requestMessages(chat);
    expect(first).toEqual({
      role: 'user',
      content: 'what is this\n\n(Pictures the user sent here: 2. You can no longer see them.)',
    });
    expect(latest).toEqual({ role: 'user', content: '(Pictures the user sent here: 1. You can no longer see them.)' });
    expect(researchRequest([...chat, message('user', 'next')], 'some-model').history).toHaveLength(3);
  });
});

describe('messages with files', () => {
  const chat = [
    message('user', 'when is it due', { id: 'first', documentNames: ['plan.docx', 'week6.pptx'] }),
    message('assistant', 'On 14 January.'),
    message('user', '', { id: 'latest', documentNames: ['notes.pdf'], pictureCount: 1 }),
  ];
  const plan = [{ name: 'plan.docx', text: 'Due on 14 January.' }, { name: 'week6.pptx', text: 'Slide 1' }];
  const notes = [{ name: 'notes.pdf', text: 'Page 1' }];

  it('carry their text, and ask for a summary of one sent without words', () => {
    expect(requestMessages(chat.slice(0, 2), new Map(), new Map([['first', plan]]))[0])
      .toEqual({ role: 'user', content: 'when is it due', documents: plan });
    const alone = [message('user', '', { id: 'latest', documentNames: ['notes.pdf'] })];
    expect(requestMessages(alone, new Map(), new Map([['latest', notes]])))
      .toEqual([{ role: 'user', content: 'Summarise this.', documents: notes }]);
  });

  it('name the ones the model can no longer read', () => {
    const [first, , latest] = requestMessages(chat, new Map([['latest', ['c']]]), new Map([['latest', notes]]));
    expect(first).toEqual({
      role: 'user',
      content: 'when is it due\n\n(Files the user attached here: plan.docx, week6.pptx. You can no longer read them.)',
    });
    expect(latest).toEqual({ role: 'user', content: 'What does this show?', images: ['c'], documents: notes });
    expect(JSON.stringify(researchRequest([...chat, message('user', 'next')], 'm'))).not.toContain('Page 1');
  });
});

describe('tool cards', () => {
  const start = (id: string, tool = 'list_add') => startedToolCall({ id, tool, arguments: { title: id } }, 'made-up');

  it('starts a card with readable arguments', () => {
    expect(start('a')).toEqual({ id: 'a', tool: 'list_add', arguments: '{"title":"a"}', status: 'running' });
    expect(startedToolCall({ tool: 'list_add' }, 'made-up').id).toBe('made-up');
  });

  it('finishes the call with the same id when two run together', () => {
    const calls = withFinishedToolCall([start('a'), start('b')], {
      id: 'b', tool: 'list_add', success: true, latency: 12, result: 'Added.',
    });
    expect(calls.map((call) => call.status)).toEqual(['running', 'success']);
    expect(calls[1]).toMatchObject({ latency: 12, result: 'Added.' });
  });

  it('falls back to the tool name, and ignores a result nobody waits for', () => {
    const calls: ToolCallInfo[] = [start('a')];
    expect(withFinishedToolCall(calls, { tool: 'list_add', success: false })[0].status).toBe('error');
    expect(withFinishedToolCall(calls, { id: 'z', tool: 'list_add', success: true })).toEqual(calls);
  });

  it('keeps long texts short, because they are saved with the chat', () => {
    const long = 'x'.repeat(TOOL_TEXT_LIMIT * 3);
    const [call] = withFinishedToolCall([startedToolCall({ id: 'a', tool: 't', arguments: long }, '')], {
      id: 'a', success: true, result: long,
    });
    expect(call.arguments).toHaveLength(TOOL_TEXT_LIMIT + 1);
    expect(call.result).toHaveLength(TOOL_TEXT_LIMIT + 1);
  });
});

describe('a research request', () => {
  it('asks the last message, and takes the six before it along in order', () => {
    const chat = Array.from({ length: 10 }, (_, n) => message(n % 2 ? 'user' : 'assistant', `m${n}`));
    const request = researchRequest(chat, 'some-model');
    expect(request).toMatchObject({ query: 'm9', model: 'some-model' });
    expect(request.history.map((m) => m.content)).toEqual(['m3', 'm4', 'm5', 'm6', 'm7', 'm8']);
    expect(request.history[0]).toEqual({ role: 'user', content: 'm3' });
    expect(researchRequest([message('user', 'first')], 'some-model')).toEqual({
      query: 'first', model: 'some-model', history: [],
    });
  });

  it('leaves out tool steps and the reason a reply failed', () => {
    const { history } = researchRequest([
      message('user', 'add milk'),
      message('assistant', 'half', {
        outcome: { kind: 'error', detail: 'connection refused' },
        toolCalls: [{ id: 't', tool: 'list_add', arguments: '{}', status: 'success', result: 'Added.' }],
      }),
      message('user', 'and now?'),
    ], 'some-model');
    expect(history.map((m) => m.role)).toEqual(['user', 'assistant']);
    expect(history[1].content).toContain('failed');
    expect(JSON.stringify(history)).not.toMatch(/connection refused|Added\.|half/);
  });
});

describe('failed replies', () => {
  it('are recognised by their error field only', () => {
    expect(chunkFailure({ error: { message: 'model crashed' } })).toBe('model crashed');
    expect(chunkFailure({ error: {} })).toBe('No reason was given.');
    expect(chunkFailure({})).toBeNull();
  });
});

describe('the reply while it is written', () => {
  const shown = (...events: [string, Record<string, unknown>][]) =>
    events.reduce((reply, [event, data]) => withReplyPreview(reply, event, data) ?? reply, NO_REPLY_TEXT);

  it('grows with each piece and starts again when taken back', () => {
    expect(shown(['reply_text', { text: 'One ' }], ['reply_text', { text: 'moment' }]).text).toBe('One moment');
    expect(shown(['reply_text', { text: 'One ' }], ['reply_withdrawn', {}], ['reply_text', { text: 'Done' }]).text).toBe('Done');
  });

  it('is replaced by the final text, which may come in several pieces', () => {
    const preview = shown(['reply_text', { text: 'I have added' }]);
    const first = withReplyText(preview, 'I could not ');
    expect(first.text).toBe('I could not ');
    expect(withReplyText(first, 'add it.').text).toBe('I could not add it.');
    expect(withReplyText(withReplyText(NO_REPLY_TEXT, 'a'), 'b').text).toBe('ab');
  });

  it('ignores every other event', () => {
    expect(withReplyPreview(NO_REPLY_TEXT, undefined, { choices: [] })).toBeNull();
    expect(withReplyPreview(NO_REPLY_TEXT, 'tool_call_start', {})).toBeNull();
  });
});

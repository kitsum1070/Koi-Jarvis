import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const state = vi.hoisted(() => ({
  current: {} as Record<string, unknown>,
}));

vi.mock('../../lib/store', () => ({
  useAppStore: Object.assign(
    (selector: (s: Record<string, unknown>) => unknown) => selector(state.current),
    { getState: () => state.current },
  ),
  generateId: () => 'id',
}));
vi.mock('../../hooks/useSpeech', () => ({
  useSpeech: () => ({
    state: 'idle',
    error: null,
    available: false,
    startRecording: vi.fn(),
    stopRecording: vi.fn(),
  }),
}));

import { InputArea } from './InputArea';
import { beginChatRequest, endChatRequest, type ChatRequest } from '../../lib/chat-request';
import { writeDraft } from '../../lib/chat-drafts';

function setState(overrides: {
  streaming?: 'here' | 'elsewhere';
  modelLoading?: boolean;
  activeId?: string;
  selectedModel?: string;
}) {
  state.current = {
    activeId: overrides.activeId ?? 'chat-a',
    selectedModel: overrides.selectedModel ?? 'qwen3:8b',
    streamState: {
      conversationId: overrides.streaming === 'elsewhere' ? 'chat-b' : 'chat-a',
      isStreaming: overrides.streaming !== undefined,
      phase: '',
      elapsedMs: 0,
      activeToolCalls: [],
      content: '',
    },
    messages: [],
    settings: { speechEnabled: false, maxTokens: 1024, temperature: 0.7 },
    createConversation: vi.fn(),
    addMessage: vi.fn(),
    updateLastAssistant: vi.fn(),
    setStreamState: vi.fn(),
    resetStream: vi.fn(),
    modelLoading: overrides.modelLoading ?? false,
    deepResearch: false,
    setDeepResearch: vi.fn(),
  };
}

function textareaTag(html: string): string {
  const tag = html.match(/<textarea[^>]*>/)?.[0];
  if (!tag) throw new Error('no message box rendered');
  return tag;
}

let request: ChatRequest | null = null;

describe('chat message box', () => {
  beforeEach(() => setState({}));
  afterEach(() => {
    if (request) endChatRequest(request);
    request = null;
    writeDraft('chat-a', '');
    writeDraft('chat-b', '');
  });

  it('stays editable while a reply streams in this chat', () => {
    setState({ streaming: 'here' });
    const html = renderToStaticMarkup(<InputArea />);

    expect(textareaTag(html)).not.toMatch(/\sdisabled/);
    expect(textareaTag(html)).toMatch(/aria-describedby=/);
    expect(html).toContain('title="Stop generating"');
    expect(html).toContain('Still replying.');
  });

  it('stays editable while a reply streams in another chat, with sending held', () => {
    setState({ streaming: 'elsewhere' });
    const html = renderToStaticMarkup(<InputArea />);

    expect(textareaTag(html)).not.toMatch(/\sdisabled/);
    expect(html).not.toContain('title="Stop generating"');
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*title="Send message"/);
    expect(html).toContain('Replying in another chat');
  });

  it('stays editable while a model loads', () => {
    setState({ modelLoading: true });
    const html = renderToStaticMarkup(<InputArea />);

    expect(textareaTag(html)).not.toMatch(/\sdisabled/);
    expect(html).toContain('Loading the model.');
  });

  it('shows the key hints when nothing is in the way', () => {
    const html = renderToStaticMarkup(<InputArea />);

    expect(textareaTag(html)).not.toMatch(/\sdisabled/);
    expect(textareaTag(html)).not.toMatch(/aria-describedby=/);
    expect(html).toContain('Shift+Enter');
  });

  it('keeps Send unavailable after Stop until the stopped reply has finished', () => {
    writeDraft('chat-a', 'next question');
    // Stop has cleared the stream, but the stopped request is still saving.
    request = beginChatRequest();
    const stopping = renderToStaticMarkup(<InputArea />);

    expect(stopping).not.toContain('title="Stop generating"');
    expect(stopping).toMatch(/<button[^>]*disabled=""[^>]*title="Send message"/);
    expect(stopping).toContain('Stopping the reply.');
    expect(textareaTag(stopping)).not.toMatch(/\sdisabled/);
    expect(stopping).toContain('next question</textarea>');

    endChatRequest(request!);
    request = null;
    const ready = renderToStaticMarkup(<InputArea />);

    expect(ready).not.toMatch(/<button[^>]*disabled=""[^>]*title="Send message"/);
    expect(ready).toContain('title="Send message"');
    expect(ready).toContain('Shift+Enter');
  });

  it('brings back the unsent draft of each chat when the box is shown again', () => {
    writeDraft('chat-a', 'draft for A');
    writeDraft('chat-b', 'draft for B');

    expect(renderToStaticMarkup(<InputArea />)).toContain('draft for A</textarea>');
    setState({ activeId: 'chat-b' });
    expect(renderToStaticMarkup(<InputArea />)).toContain('draft for B</textarea>');
  });

  it('names the model picker shortcut for this platform, not the Apple one on Windows', () => {
    vi.stubGlobal('navigator', { platform: 'Win32', userAgent: 'Windows NT 10.0' });
    try {
      setState({ selectedModel: '' });
      const html = renderToStaticMarkup(<InputArea />);

      expect(textareaTag(html)).toContain('placeholder="Pick a model first (Ctrl+K)..."');
      expect(html).toContain('title="Pick a model first (Ctrl+K)"');
      expect(html).not.toContain('⌘');
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('has a polite status region for held sends, empty until one happens', () => {
    setState({ streaming: 'here' });
    const html = renderToStaticMarkup(<InputArea />);

    expect(html).toMatch(/<div role="status" class="sr-only"><\/div>/);
  });

  it('draws the hint line stronger than the secondary text colour, for 4.5:1', () => {
    setState({ streaming: 'here' });
    const html = renderToStaticMarkup(<InputArea />);

    expect(html).toMatch(
      /color:color-mix\(in srgb, var\(--color-text-secondary\) 80%, var\(--color-text\)\)"><span id="[^"]+">Still replying/,
    );
    expect(html).not.toMatch(/color-text-tertiary\)"><span id=/);
  });
});

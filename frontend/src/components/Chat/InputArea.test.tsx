import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const state = vi.hoisted(() => ({
  current: {} as Record<string, unknown>,
  speech: 'idle',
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
    state: state.speech,
    error: null,
    available: false,
    startRecording: vi.fn(),
    stopRecording: vi.fn(),
  }),
}));

import { InputArea } from './InputArea';
import { beginChatRequest, endChatRequest, type ChatRequest } from '../../lib/chat-request';
import { writeDraft } from '../../lib/chat-drafts';
import { writeDraftDocuments } from '../../lib/chat-documents';
import { keepSentPictures } from '../../lib/chat-pictures';

function setState(overrides: {
  streaming?: 'here' | 'elsewhere';
  modelLoading?: boolean;
  activeId?: string;
  selectedModel?: string;
  saveProblem?: string;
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
    messagesStatus: 'ready',
    saveProblem: overrides.saveProblem ?? null,
    settings: { speechEnabled: false, maxTokens: 1024, temperature: 0.7 },
    addMessage: vi.fn(),
    updateReply: vi.fn(),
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

  it('says when the latest messages are not saved', () => {
    expect(renderToStaticMarkup(<InputArea />)).not.toContain('Not saved yet');
    setState({ saveProblem: 'waiting' });
    expect(renderToStaticMarkup(<InputArea />)).toContain('kept in this browser and sent again');
    setState({ saveProblem: 'page-only' });
    expect(renderToStaticMarkup(<InputArea />)).toContain('Leave this page open');
    setState({ saveProblem: 'deleted' });
    expect(renderToStaticMarkup(<InputArea />)).toContain('This chat was deleted');
  });

  it('says a follow-up goes without the pictures above, and holds it while the model is checked', () => {
    writeDraft('chat-a', 'and how much is it worth?');
    keepSentPictures('sent-1', [{ id: 'p1', data: 'AAAA' }]);
    state.current.messages = [{ id: 'sent-1', role: 'user', content: 'what is this?', timestamp: 1, pictureCount: 1 }];
    const sendTag = (html: string) => html.match(/<button[^>]*aria-label="Send message"[^>]*>/)?.[0];

    // Effects do not run here, so the model has not been checked yet.
    const checking = renderToStaticMarkup(<InputArea />);
    expect(sendTag(checking)).toContain('disabled=""');
    expect(checking).not.toContain('will not be sent');

    state.current.deepResearch = true;
    const refused = renderToStaticMarkup(<InputArea />);
    expect(refused).toContain('The pictures above will not be sent. Deep Research works with text only.');
    expect(sendTag(refused)).not.toContain('disabled=""');

    // After a reload nothing is left to send or to check.
    state.current.deepResearch = false;
    keepSentPictures('sent-1', []);
    expect(sendTag(renderToStaticMarkup(<InputArea />))).not.toContain('disabled=""');
    writeDraft('chat-a', '');
  });

  it('shows the files waiting to be sent, each with a way to remove it', () => {
    writeDraftDocuments('chat-a', [{ id: 'd1', name: 'week 6 <slides>.pptx', text: 'Slide 1' }]);
    try {
      const html = renderToStaticMarkup(<InputArea />);
      expect(html).toContain('aria-label="Files to send"');
      expect(html).toContain('week 6 &lt;slides&gt;.pptx</span>');
      expect(html).toContain('aria-label="Remove week 6 &lt;slides&gt;.pptx"');
      expect(html).not.toContain('Slide 1');
      // The model is still being checked, so the file waits.
      expect(html.match(/<button[^>]*aria-label="Send message"[^>]*>/)?.[0]).toContain('disabled=""');

      state.current.deepResearch = true;
      expect(renderToStaticMarkup(<InputArea />)).toContain('Deep Research cannot read attached files.');
    } finally {
      writeDraftDocuments('chat-a', []);
    }
  });

  it('offers pictures and readable files through one button', () => {
    const html = renderToStaticMarkup(<InputArea />);
    expect(html).toContain('aria-label="Attach pictures or files"');
    expect(html).toContain('accept="image/*,.pdf,.docx,.pptx,.txt,.md,.csv"');
    expect(html).not.toContain('Files to send');
  });

  it('keeps a way to stop the microphone while a reply streams', () => {
    state.speech = 'recording';
    try {
      for (const streaming of ['here', 'elsewhere'] as const) {
        setState({ streaming });
        const button = renderToStaticMarkup(<InputArea />).match(/<button[^>]*aria-label="Voice input"[^>]*>/)?.[0];
        expect(button).toContain('aria-pressed="true"');
        expect(button).not.toContain('aria-disabled');
      }
    } finally {
      state.speech = 'idle';
    }
    setState({ streaming: 'here' });
    expect(renderToStaticMarkup(<InputArea />)).toMatch(/<button[^>]*aria-disabled="true"[^>]*aria-label="Voice input"/);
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

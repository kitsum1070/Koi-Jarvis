import { useRef, useEffect } from 'react';
import { Link } from 'react-router';
import { MessageBubble } from './MessageBubble';
import { InputArea } from './InputArea';
import { ChatLoading } from './ChatLoading';
import { StreamingDots } from './StreamingDots';
import { useAppStore } from '../../lib/store';
import { shouldAutoplayFinishedReply, useTtsStore } from '../../lib/tts';
import { stripThinkTags } from '../../lib/message-text';
import { PanelRightOpen, PanelRightClose, Database, MessageSquare } from 'lucide-react';
import { askExamples } from '../../lib/ask-examples';
import { prepareChatDraft } from '../../lib/open-chat-draft';
import { TodaySummary } from '../Dashboard/TodaySummary';
import { useToolSelection } from '../../hooks/useToolSelection';

export function ChatArea() {
  const activeId = useAppStore((s) => s.activeId);
  const messages = useAppStore((s) => s.messages);
  const messagesStatus = useAppStore((s) => s.messagesStatus);
  const streamState = useAppStore((s) => s.streamState);
  const systemPanelOpen = useAppStore((s) => s.settings.systemPanelOpen);
  const togglePart = useAppStore((s) => s.togglePart);
  const listRef = useRef<HTMLDivElement>(null);
  const shouldAutoScroll = useRef(true);
  const wasStreaming = useRef(false);
  const lastScrollTop = useRef(0);
  const isCurrentChatStreaming = streamState.isStreaming && streamState.conversationId === activeId;
  const liveId = isCurrentChatStreaming ? streamState.messageId : null;

  // Autoplay: speak a reply once it is finished, never while it streams -- a
  // partial sentence would be synthesized and then cut off by the next chunk.
  // autoSpokenId fences the message so re-renders cannot repeat it.
  const voiceOutputEnabled = useAppStore((s) => s.settings.voiceOutputEnabled);
  const voiceAutoplay = useAppStore((s) => s.settings.voiceAutoplay);
  // Probe the backend as soon as voice output is switched on. Without this the
  // first reply could never autoplay: `available` is only set by ensureHealth,
  // which until now ran solely from the per-message read-aloud button -- and
  // that button does not exist until a reply is already on screen.
  useEffect(() => {
    if (!voiceOutputEnabled) return;
    useTtsStore.getState().ensureHealth();
  }, [voiceOutputEnabled]);

  // Speak on the falling edge of a stream -- the moment a reply finishes -- and
  // never merely because a finished reply happens to be on screen. Opening the
  // app or switching conversations would otherwise read stale history aloud,
  // and browsers block that anyway: playback with no preceding user gesture is
  // rejected outright, so the failure would be silent in both senses.
  const streamingConversationRef = useRef<string | null>(null);
  const streamingMessageRef = useRef<string | null>(null);
  useEffect(() => {
    // Another tab may have added to the chat, so this need not be the last message.
    const finished = messages.find((message) => message.id === streamingMessageRef.current);
    const tts = useTtsStore.getState();
    const justFinished = shouldAutoplayFinishedReply(
      streamingConversationRef.current,
      activeId,
      streamState.isStreaming,
      finished,
      tts.autoSpokenId,
    );
    streamingConversationRef.current = isCurrentChatStreaming ? activeId : null;
    streamingMessageRef.current = liveId;

    if (!justFinished) return;
    if (!voiceOutputEnabled || !voiceAutoplay) return;

    if (!finished || activeId === null) return;

    // Model loading may still be in flight when a fast reply completes. Wait
    // for the probe, then confirm that this is still the active finished reply.
    const completedConversationId = activeId;
    const completedMessageId = finished.id;
    void tts.ensureHealth().then(() => {
      const app = useAppStore.getState();
      const currentTts = useTtsStore.getState();
      const current = app.messages.find((message) => message.id === completedMessageId);
      if (app.activeId !== completedConversationId || app.streamState.isStreaming) return;
      if (!app.settings.voiceOutputEnabled || !app.settings.voiceAutoplay) return;
      if (!current || currentTts.available !== true) return;
      if (currentTts.autoSpokenId === completedMessageId) return;

      const text = stripThinkTags(current.content);
      if (!text) return;
      currentTts.markAutoSpoken(completedMessageId);
      void currentTts.speak(completedMessageId, text);
    });
  }, [activeId, messages, streamState.isStreaming, isCurrentChatStreaming, liveId, voiceOutputEnabled, voiceAutoplay]);
  const currentStreamContent = isCurrentChatStreaming ? streamState.content : '';

  const tools = useToolSelection();

  useEffect(() => {
    // Sending a message always pins the view to the bottom, even if the
    // user had scrolled up to read earlier messages.
    if (isCurrentChatStreaming && !wasStreaming.current) {
      shouldAutoScroll.current = true;
    }
    wasStreaming.current = isCurrentChatStreaming;
    if (shouldAutoScroll.current && listRef.current) {
      listRef.current.scrollTop = listRef.current.scrollHeight;
    }
  }, [messages, currentStreamContent, isCurrentChatStreaming]);

  const handleScroll = () => {
    if (!listRef.current) return;
    const { scrollTop, scrollHeight, clientHeight } = listRef.current;
    const distance = scrollHeight - scrollTop - clientHeight;
    const scrolledUp = scrollTop < lastScrollTop.current;
    lastScrollTop.current = scrollTop;
    if (scrolledUp && distance >= 1) {
      // Any upward scroll away from the bottom stops autoscroll immediately,
      // so streaming content never fights the user (no jitter). Sub-1px
      // upward movement (elastic bounce settling at the bottom) is ignored.
      shouldAutoScroll.current = false;
    } else if (!scrolledUp) {
      // Re-engage when scrolled back to the bottom. < 2 rather than < 1:
      // at fractional zoom levels the at-bottom residual can reach 1px,
      // which would otherwise leave autoscroll permanently disengaged.
      shouldAutoScroll.current = distance < 2;
    }
  };

  const isEmpty = messages.length === 0 && !isCurrentChatStreaming;

  const PanelIcon = systemPanelOpen ? PanelRightClose : PanelRightOpen;

  return (
    <div className="flex flex-col h-full">
      {/* Toggle bar. With the panel closed this sits under the fixed approvals bell, so leave room for it. */}
      <div className={`flex items-center justify-end pl-3 ${systemPanelOpen ? 'pr-3' : 'pr-14'} py-1.5 shrink-0`}>
        <button
          onClick={() => togglePart('systemPanelOpen')}
          className="p-1.5 rounded-md transition-colors cursor-pointer"
          style={{ color: 'var(--color-text-tertiary)' }}
          title={`${systemPanelOpen ? 'Hide' : 'Show'} system panel (${navigator.platform.includes('Mac') ? '⌘' : 'Ctrl'}+I)`}
          aria-label={`${systemPanelOpen ? 'Hide' : 'Show'} system panel`}
          aria-expanded={systemPanelOpen}
          aria-keyshortcuts="Control+I"
        >
          <PanelIcon size={16} />
        </button>
      </div>

      <div
        ref={listRef}
        onScroll={handleScroll}
        className="flex-1 overflow-y-auto"
      >
        {messagesStatus !== 'ready' ? <ChatLoading failed={messagesStatus === 'failed'} /> : isEmpty ? (
          <div className="flex flex-col items-center justify-center min-h-full px-4 py-6">
            <TodaySummary className="w-full max-w-lg mb-8" />
            <h2 className="text-2xl font-semibold mb-2 text-center" style={{ color: 'var(--color-text)' }}>
              What can I do for you?
            </h2>
            <p className="text-sm text-center max-w-sm mb-6" style={{ color: 'var(--color-text-secondary)' }}>
              Ask anything, or start with an example you can edit.
            </p>
            {/* The space is kept while the list loads, so nothing below it jumps. */}
            <div className="flex flex-wrap justify-center content-center gap-2 mb-8 max-w-2xl min-h-32">
              {tools !== undefined && askExamples(tools).map((example) => (
                <button
                  key={example}
                  onClick={() => {
                    prepareChatDraft(example);
                    requestAnimationFrame(() => document.querySelector<HTMLTextAreaElement>('[aria-label="Message Koi-Jarvis"]')?.focus());
                  }}
                  className="rounded-lg border border-[var(--color-border)] px-3.5 py-2 text-sm hover:bg-[var(--color-bg-secondary)] cursor-pointer"
                >
                  {example}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap justify-center gap-x-6 gap-y-2 mb-4 text-xs text-[var(--color-text-secondary)]">
              <Link to="/data-sources" className="flex items-center gap-1.5 hover:underline">
                <Database size={14} aria-hidden="true" /> Connect data sources
              </Link>
              <Link to="/data-sources?tab=messaging" className="flex items-center gap-1.5 hover:underline">
                <MessageSquare size={14} aria-hidden="true" /> Set up messaging
              </Link>
            </div>
            <p className="text-xs text-center max-w-md text-[var(--color-text-secondary)]">Jarvis keeps these chats on your computer, so every browser shows the same ones. Koi keeps a separate conversation.</p>
          </div>
        ) : (
          <div className="max-w-[var(--chat-max-width)] mx-auto px-4 py-6">
            {messages.map((msg) => (
              <MessageBubble key={msg.id} message={msg} isLive={msg.id === liveId} />
            ))}
            {(() => {
              if (!isCurrentChatStreaming || streamState.content !== '') return null;
              // For research messages the ResearchTimeline handles its own
              // pre-content loading state — suppress the generic dots.
              if (messages.find((msg) => msg.id === liveId)?.isResearch) return null;
              return (
                <div className="flex justify-start mb-4">
                  <StreamingDots phase={streamState.phase} />
                </div>
              );
            })()}
          </div>
        )}
      </div>
      <InputArea />
    </div>
  );
}

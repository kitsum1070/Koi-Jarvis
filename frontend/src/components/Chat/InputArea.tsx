import { useState, useRef, useCallback, useEffect, useId, useMemo } from 'react';
import { Paperclip, Send, Square, Search } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore, generateId } from '../../lib/store';
import { streamChat, streamResearch } from '../../lib/sse';
import { apiFetch, fetchSavings, getBase } from '../../lib/api';
import { readyModel } from '../../lib/ready-model';
import { listConnectors, getSyncStatus } from '../../lib/connectors-api';
import {
  NO_REPLY_TEXT,
  chunkFailure,
  newReply,
  requestMessages,
  requestReplySettings,
  researchRequest,
  startedToolCall,
  withFinishedToolCall,
  withReplyPreview,
  withReplyText,
} from '../../lib/chat-reply';
import {
  abortChatRequest,
  beginChatRequest,
  chatRequestRunning,
  endChatRequest,
  pageClosing,
  useChatRequestRunning,
} from '../../lib/chat-request';
import {
  attachmentsHeldBy,
  focusIsNowhere,
  handFocusOnRemoval,
  heldNotice,
  inputHint,
  inputKeyAction,
  repliedWithDigest,
  sendBlock,
} from '../../lib/chat-input';
import { draftKey, readDraft, takeSendRequest, useDraft, writeDraft } from '../../lib/chat-drafts';
import { saveUserMessage } from '../../lib/chat-send';
import { ATTACHABLE, DOCUMENTS_MAX, documentsForRequest, documentsRefused, sentDocuments } from '../../lib/chat-documents';
import { PICTURES_MAX, pastedFiles, picturesForRequest, picturesRefused, sentPictures } from '../../lib/chat-pictures';
import { modShortcutLabel } from '../../lib/platform';
import {
  engineFromCompletionChunk,
  resolveChatEngine,
} from '../../lib/chat-telemetry';
import { DraftDocuments } from './DraftDocuments';
import { DraftPictures } from './DraftPictures';
import { MicButton } from './MicButton';
import { SaveNotice } from './SaveNotice';
import { useChatAttachments } from '../../hooks/useChatAttachments';
import { useSpeech } from '../../hooks/useSpeech';
import type {
  ChatMessage,
  MessageTelemetry,
  ResearchSearchTrace,
  ResearchSource,
  TokenUsage,
  ToolCallInfo,
} from '../../types';

/** Longest wait for the audio check after a morning digest reply. */
const DIGEST_CHECK_MS = 3000;
/** How often a reply is drawn while it is written. */
const REPLY_DRAW_MS = 80;

// While Deep Research is toggled on, poll connected sources for sync
// progress so we can surface "Searching over N items — sync in progress"
// next to the toggle. Polling is gated on `enabled` so toggling DR off
// stops the network chatter immediately.
function useResearchCorpusSync(enabled: boolean): {
  syncing: boolean;
  itemsSynced: number;
} {
  const [state, setState] = useState({ syncing: false, itemsSynced: 0 });

  useEffect(() => {
    if (!enabled) {
      setState({ syncing: false, itemsSynced: 0 });
      return;
    }
    let cancelled = false;

    const poll = async () => {
      try {
        const list = await listConnectors();
        const connected = list.filter((c) => c.connected);
        if (connected.length === 0) {
          if (!cancelled) setState({ syncing: false, itemsSynced: 0 });
          return;
        }
        const results = await Promise.all(
          connected.map(async (c) => {
            try {
              return await getSyncStatus(c.connector_id);
            } catch {
              return null;
            }
          }),
        );
        let syncing = false;
        let itemsSynced = 0;
        for (const r of results) {
          if (!r) continue;
          if (r.state === 'syncing') syncing = true;
          itemsSynced += r.items_synced ?? 0;
        }
        if (!cancelled) setState({ syncing, itemsSynced });
      } catch {
        // Network blip — leave previous state intact.
      }
    };

    poll();
    const interval = setInterval(poll, 5000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [enabled]);

  return state;
}

export function InputArea() {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const hintId = useId();
  // Announced once when a send has to wait; see heldNotice.
  const [held, setHeld] = useState('');

  const activeId = useAppStore((s) => s.activeId);
  const [input, setInput] = useDraft(draftKey(activeId));
  const selectedModel = useAppStore((s) => s.selectedModel);
  const openModelPicker = useAppStore((s) => s.setCommandPaletteOpen);
  const selectedModelExplicit = useAppStore((s) => s.selectedModelExplicit);
  const models = useAppStore((s) => s.models);
  const modelUnavailable = !!selectedModel && selectedModelExplicit && !models.some((model) => model.id === selectedModel);
  const streamState = useAppStore((s) => s.streamState);
  const messages = useAppStore((s) => s.messages);
  const speechEnabled = useAppStore((s) => s.settings.speechEnabled);
  const maxTokens = useAppStore((s) => s.settings.maxTokens);
  const temperature = useAppStore((s) => s.settings.temperature);
  const includeMemoryContext = useAppStore((s) => s.settings.includeMemoryContext);
  const addMessage = useAppStore((s) => s.addMessage);
  const updateReply = useAppStore((s) => s.updateReply);
  const setStreamState = useAppStore((s) => s.setStreamState);
  const resetStream = useAppStore((s) => s.resetStream);
  const modelLoading = useAppStore((s) => s.modelLoading);
  const deepResearch = useAppStore((s) => s.deepResearch);
  const setDeepResearch = useAppStore((s) => s.setDeepResearch);
  const corpusSync = useResearchCorpusSync(deepResearch);
  const isCurrentChatStreaming = streamState.isStreaming && streamState.conversationId === activeId;
  // Stop clears the stream at once, but the stopped request still saves what
  // it had before the next one may start; sending follows the request itself.
  const requestRunning = useChatRequestRunning();
  const replying = requestRunning || streamState.isStreaming;
  const hint = inputHint({
    replyingHere: isCurrentChatStreaming,
    replyingElsewhere: streamState.isStreaming && !isCurrentChatStreaming,
    stopping: requestRunning && !streamState.isStreaming,
    modelLoading,
  });

  const picturesSentBefore = messages.some((message) => sentPictures(message.id).length > 0);
  const documentsSentBefore = messages.some((message) => sentDocuments(message.id).length > 0);
  const attachInputRef = useRef<HTMLInputElement>(null);
  const {
    pictures,
    documents,
    addingPictures,
    readingFiles,
    dragging,
    announcement,
    pictureSupport,
    documentSupport,
    add,
    removePicture,
    removeDocument,
  } = useChatAttachments({
    conversationId: activeId,
    model: selectedModel,
    picturesSentBefore,
    documentsSentBefore,
    replying,
  });
  const picturesNotSent = pictures.length > 0 || picturesSentBefore ? picturesRefused(deepResearch, pictureSupport) : null;
  const documentsNotSent = documents.length > 0 || documentsSentBefore ? documentsRefused(deepResearch, documentSupport) : null;
  const attachmentsHeld = attachmentsHeldBy({
    waiting: pictures.length > 0,
    sentBefore: picturesSentBefore,
    refused: picturesNotSent,
    checking: pictureSupport.state === 'checking',
  }) ?? attachmentsHeldBy({
    waiting: documents.length > 0,
    sentBefore: documentsSentBefore,
    refused: documentsNotSent,
    checking: documentSupport.state === 'checking',
  }) ?? (addingPictures ? 'Adding the picture.' : readingFiles ? 'Reading the file.' : null);
  const attachments = pictures.length + documents.length;
  const hasDraft = !!input.trim() || attachments > 0;

  useEffect(() => {
    if (!replying && !modelLoading && !attachmentsHeld) setHeld('');
  }, [replying, modelLoading, attachmentsHeld]);

  // Opening the chat (a page shortcut, a link, a reload) leaves the keyboard
  // on the page; put it in the box, after any draft kept from before. A
  // control that has the keyboard keeps it.
  useEffect(() => {
    const el = textareaRef.current;
    if (!el || !focusIsNowhere(document)) return;
    el.focus();
    el.setSelectionRange(el.value.length, el.value.length);
  }, []);

  // An open chat is about to be written in; so is a box the user comes back to.
  useEffect(readyModel, [selectedModel]);

  // Stop disappears when a reply finishes on its own; if it had the keyboard,
  // the box takes it over.
  const stopRef = useMemo(() => handFocusOnRemoval(() => textareaRef.current), []);

  const {
    state: speechState,
    error: speechError,
    available: speechAvailable,
    startRecording,
    stopRecording,
  } = useSpeech();

  // Abort in-flight stream when the user switches models mid-generation.
  // This prevents errors from trying to continue a stream with a stale model.
  const prevModelRef = useRef(selectedModel);
  useEffect(() => {
    if (prevModelRef.current !== selectedModel && streamState.isStreaming) {
      abortChatRequest();
      if (timerRef.current) {
        clearInterval(timerRef.current);
        timerRef.current = null;
      }
      resetStream();
    }
    prevModelRef.current = selectedModel;
  }, [selectedModel, streamState.isStreaming, resetStream]);

  const recording = speechState === 'recording';
  const micDisabled = !recording && (!speechEnabled || !speechAvailable || streamState.isStreaming);
  const micReason: 'not-enabled' | 'no-backend' | 'streaming' | undefined =
    !speechEnabled ? 'not-enabled'
    : !speechAvailable ? 'no-backend'
    : streamState.isStreaming ? 'streaming'
    : undefined;

  useEffect(() => {
    if (speechError) {
      toast.error(speechError, { duration: 8000 });
    }
  }, [speechError]);

  const handleMicClick = useCallback(async () => {
    if (speechState === 'recording') {
      try {
        const text = await stopRecording();
        if (text) {
          // A new chat may have been started while the words were worked out.
          const key = draftKey(activeId ?? useAppStore.getState().activeId);
          const typed = readDraft(key);
          writeDraft(key, typed ? `${typed} ${text}` : text);
        }
      } catch {
        // Error is captured in useSpeech
      }
    } else {
      await startRecording();
    }
  }, [activeId, speechState, startRecording, stopRecording]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 200) + 'px';
  }, [input]);

  const stopStreaming = useCallback(() => {
    abortChatRequest();
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    resetStream();
  }, [resetStream]);

  const sendMessage = useCallback(async () => {
    const content = input.trim();
    // While a reply is on its way (here or in another chat) or a model is
    // loading, the message waits: the draft stays in the box for later.
    const block = sendBlock({
      text: content,
      attachments,
      attachmentsHeld,
      replying: chatRequestRunning() || useAppStore.getState().streamState.isStreaming,
      modelLoading,
      selectedModel: modelUnavailable ? '' : selectedModel,
    });
    if (block === 'no-model') toast.error(`Pick a model first (${modShortcutLabel('k')})`);
    if (block === 'replying' || block === 'model-loading') {
      setHeld((now) => now || heldNotice(hint));
    }
    if (block === 'attachments') setHeld(heldNotice(attachmentsHeld));
    if (block) return;

    const saved = saveUserMessage(input, selectedModel);
    if (!saved.sent) {
      toast.error(saved.reason === 'deleted'
        ? 'This chat was deleted. Start a new chat to send your message.'
        : 'This chat is not open yet. Your message is still in the box.');
      return;
    }
    const convId = saved.conversationId;

    // Build API messages before adding assistant placeholder
    const currentMessages = useAppStore.getState().messages;
    const apiMessages = requestMessages(
      currentMessages,
      picturesForRequest(currentMessages, pictureSupport.state !== 'no'),
      documentsForRequest(currentMessages, documentSupport.state !== 'no'),
    );

    const replyId = generateId();
    addMessage(convId, newReply(replyId, deepResearch));

    // Nothing has been awaited since the check above, so no other request
    // can have started in between.
    const request = beginChatRequest();
    if (!request) return;

    // Start streaming
    const startTime = Date.now();
    const timer = setInterval(() => {
      setStreamState({ elapsedMs: Date.now() - startTime });
    }, 100);
    timerRef.current = timer;

    const controller = request.controller;

    let accumulatedContent = '';
    let outcome: ChatMessage['outcome'];
    let usage: TokenUsage | undefined;
    let complexity: { score: number; tier: string; suggested_max_tokens: number } | undefined;
    let routedEngine: string | undefined;
    let toolCalls: ToolCallInfo[] = [];
    const researchTraces: ResearchSearchTrace[] = [];
    const researchSourcesByRef = new Map<number, ResearchSource>();
    const flushSources = () =>
      Array.from(researchSourcesByRef.values()).sort((a, b) => a.ref - b.ref);
    let ttftMs: number | undefined;
    let lastFlush = 0;
    let reply = NO_REPLY_TEXT;
    // Shows the reply as it is written.
    const showReply = (next: typeof reply) => {
      reply = next;
      accumulatedContent = reply.text;
      if (reply.text) ttftMs ??= Date.now() - startTime;
      setStreamState({ content: reply.text, phase: reply.text ? '' : 'Thinking...' });
      const now = Date.now();
      if (reply.text && now - lastFlush < REPLY_DRAW_MS) return;
      lastFlush = now;
      updateReply(convId, replyId, reply.text, toolCalls.length > 0 ? toolCalls : undefined);
    };

    setStreamState({
      conversationId: convId,
      messageId: replyId,
      isStreaming: true,
      phase: deepResearch ? 'Researching...' : 'Thinking...',
      elapsedMs: 0,
      activeToolCalls: [],
      content: '',
    });
    useAppStore.getState().addLogEntry({
      timestamp: Date.now(),
      level: 'info',
      category: 'chat',
      message: deepResearch
        ? `Research: "${content.slice(0, 80)}${content.length > 80 ? '...' : ''}"`
        : `Request: "${content.slice(0, 80)}${content.length > 80 ? '...' : ''}" → ${selectedModel}`,
    });

    try {
      if (deepResearch) {
        for await (const ev of streamResearch(
          researchRequest(currentMessages, selectedModel),
          controller.signal,
        )) {
          if (ev.type === 'search_call') {
            const trace: ResearchSearchTrace = {
              id: generateId(),
              query: ev.arguments?.query ?? '',
              person: ev.arguments?.person,
              timeRange: ev.arguments?.time_range,
              status: 'pending',
            };
            researchTraces.push(trace);
            setStreamState({ phase: `Searching: ${trace.query}` });
            updateReply(
              convId,
              replyId,
              accumulatedContent,
              undefined,
              undefined,
              undefined,
              undefined,
              [...researchTraces],
              flushSources(),
            );
            useAppStore.getState().addLogEntry({
              timestamp: Date.now(),
              level: 'info',
              category: 'tool',
              message: `Search: "${trace.query}"${trace.person ? ` (person: ${trace.person})` : ''}`,
            });
          } else if (ev.type === 'search_result') {
            const pending = [...researchTraces].reverse().find((t) => t.status === 'pending');
            if (pending) {
              pending.status = 'complete';
              pending.numHits = ev.num_hits;
              pending.topTitles = ev.top_titles;
            }
            if (ev.sources) {
              for (const src of ev.sources) {
                if (src && typeof src.ref === 'number' && !researchSourcesByRef.has(src.ref)) {
                  researchSourcesByRef.set(src.ref, src);
                }
              }
            }
            updateReply(
              convId,
              replyId,
              accumulatedContent,
              undefined,
              undefined,
              undefined,
              undefined,
              [...researchTraces],
              flushSources(),
            );
          } else if (ev.type === 'synthesis') {
            if (!ttftMs) ttftMs = Date.now() - startTime;
            accumulatedContent += ev.text;
            setStreamState({ content: accumulatedContent, phase: '' });
            const now = Date.now();
            if (now - lastFlush >= 80) {
              updateReply(
                convId,
                replyId,
                accumulatedContent,
                undefined,
                undefined,
                undefined,
                undefined,
                [...researchTraces],
                flushSources(),
              );
              lastFlush = now;
            }
          } else if (ev.type === 'system_metrics') {
            // Live GPU sample — feed straight to the System panel so Power
            // (W) and Energy (kJ) tick up in real time as the agent runs.
            useAppStore.getState().setLiveEnergy({
              power_w: ev.power_w,
              energy_j: ev.energy_j,
              duration_s: ev.duration_s,
            });
          } else if (ev.type === 'error') {
            // Setup and worker failures (Ollama is not running, the model is
            // missing) usually say what to fix, so the reason is shown as well.
            const msg = ev.message || 'No reason was given.';
            outcome = { kind: 'error', detail: msg };
            useAppStore.getState().addLogEntry({
              timestamp: Date.now(),
              level: 'error',
              category: 'chat',
              message: `Deep Research error: ${msg}`,
            });
            toast.error(msg, { duration: 8000 });
          } else if (ev.type === 'done') {
            if (ev.usage) {
              usage = {
                prompt_tokens: ev.usage.prompt_tokens ?? 0,
                completion_tokens: ev.usage.completion_tokens ?? 0,
                total_tokens:
                  ev.usage.total_tokens ??
                  (ev.usage.prompt_tokens ?? 0) +
                    (ev.usage.completion_tokens ?? 0),
              };
              // Optimistically roll this research turn into the session
              // counters so the Session panel updates the moment the
              // stream finishes, regardless of how /v1/savings aggregates
              // research telemetry server-side.
              useAppStore.getState().incrementSavings(usage);
            }
            // Hold the final live numbers visible for a beat so the panel
            // doesn't flash to 0 between the SSE close and the next
            // /v1/telemetry/energy poll picking up the persisted record.
            window.setTimeout(() => {
              useAppStore.getState().setLiveEnergy(null);
            }, 1500);
            break;
          }
        }
      } else {
      for await (const sseEvent of streamChat(
          { model: selectedModel, messages: apiMessages, stream: true, ...requestReplySettings({ temperature, maxTokens }), memory_context: includeMemoryContext, preview: true, chat_id: convId },
        controller.signal,
      )) {
        const eventName = sseEvent.event;

        if (eventName === 'agent_turn_start') {
          setStreamState({ phase: 'Thinking...' });
        } else if (eventName === 'inference_start') {
          setStreamState({ phase: 'Thinking...' });
          useAppStore.getState().addLogEntry({
            timestamp: Date.now(), level: 'info', category: 'chat',
            message: `Generating with ${selectedModel}...`,
          });
        } else if (eventName === 'tool_call_start') {
          try {
            const data = JSON.parse(sseEvent.data);
            const tc = startedToolCall(data, generateId());
            toolCalls = [...toolCalls, tc];
            setStreamState({ phase: 'Working...', activeToolCalls: toolCalls });
            updateReply(convId, replyId, accumulatedContent, toolCalls);
            useAppStore.getState().addLogEntry({
              timestamp: Date.now(), level: 'info', category: 'tool',
              message: `Calling ${tc.tool}(${tc.arguments})`,
            });
          } catch {}
        } else if (eventName === 'tool_call_end') {
          try {
            const data = JSON.parse(sseEvent.data);
            toolCalls = withFinishedToolCall(toolCalls, data);
            setStreamState({ phase: 'Thinking...', activeToolCalls: toolCalls });
            updateReply(convId, replyId, accumulatedContent, toolCalls);
          } catch {}
        } else {
          try {
            const data = JSON.parse(sseEvent.data);
            const preview = withReplyPreview(reply, eventName, data);
            if (preview) {
              showReply(preview);
              continue;
            }
            const failure = chunkFailure(data);
            if (failure !== null) {
              outcome = { kind: 'error', detail: failure };
              useAppStore.getState().addLogEntry({
                timestamp: Date.now(), level: 'error', category: 'chat',
                message: `Reply failed: ${failure}`,
              });
              break;
            }
            const delta = data.choices?.[0]?.delta;
            if (data.usage) usage = data.usage;
            if (data.complexity) complexity = data.complexity;
            routedEngine = engineFromCompletionChunk(data) ?? routedEngine;
            if (delta?.content) showReply(withReplyText(reply, delta.content));
            if (data.choices?.[0]?.finish_reason === 'stop') break;
          } catch {}
        }
      }
      }
    } catch (err: any) {
      if (err.name === 'AbortError') {
        // User cancelled or model switch — keep whatever was accumulated
        outcome = { kind: 'stopped' };
      } else if (pageClosing()) {
        // The reply did not fail; it stays marked as unfinished.
        outcome = { kind: 'unfinished' };
      } else {
        const errMsg = err?.message || String(err);
        outcome = { kind: 'error', detail: errMsg };
        useAppStore.getState().addLogEntry({
          timestamp: Date.now(), level: 'error', category: 'chat',
          message: `Stream error: ${errMsg}`,
        });
      }
      // If we tore out mid-research, make sure the live System panel
      // numbers don't get stuck on the last sample.
      useAppStore.getState().setLiveEnergy(null);
    } finally {
      if (!accumulatedContent && !outcome) outcome = { kind: 'error', detail: 'No reply was received.' };
      const totalMs = Date.now() - startTime;
      const appState = useAppStore.getState();
      const selectedOwner = appState.models.find((m) => m.id === selectedModel)?.owned_by;
      const engineLabel = resolveChatEngine({
        routedEngine,
        serverEngine: appState.serverInfo?.engine,
        selectedModel,
        selectedOwner,
      });
      const telemetry: MessageTelemetry = {
        engine: engineLabel,
        model_id: selectedModel,
        total_ms: totalMs,
        ttft_ms: ttftMs,
        tokens_per_sec: usage?.completion_tokens
          ? usage.completion_tokens / (totalMs / 1000)
          : undefined,
        complexity_score: complexity?.score,
        complexity_tier: complexity?.tier,
        suggested_max_tokens: complexity?.suggested_max_tokens,
      };
      // A morning digest reply may come with audio. Only digest replies ask,
      // a stopped reply does not, and Stop or a time limit cuts the check
      // short, because sending is only possible again once it is done.
      let audioMeta: { url: string } | undefined;
      if (!controller.signal.aborted && repliedWithDigest(toolCalls)) {
        try {
          const digestRes = await apiFetch('/api/digest', {
            signal: AbortSignal.any([controller.signal, AbortSignal.timeout(DIGEST_CHECK_MS)]),
          });
          if (digestRes.ok) {
            const digest = await digestRes.json();
            if (digest.audio_available) {
              audioMeta = { url: `${getBase()}/api/digest/audio` };
            }
          }
        } catch {
          // No digest today, the server is unavailable or the check was cut short
        }
      }

      try {
        updateReply(
          convId,
          replyId,
          accumulatedContent,
          toolCalls.length > 0 ? toolCalls : undefined,
          usage,
          telemetry,
          audioMeta,
          researchTraces.length > 0 ? researchTraces : undefined,
          researchSourcesByRef.size > 0 ? flushSources() : undefined,
          outcome ?? null,
        );
      } finally {
        // The reply ends even if saving it failed; otherwise the chat would
        // stay busy and never send again.
        clearInterval(timer);
        if (timerRef.current === timer) timerRef.current = null;
        resetStream();
        endChatRequest(request);
      }
      useAppStore.getState().addLogEntry({
        timestamp: Date.now(), level: 'info', category: 'chat',
        message: `Response: ${accumulatedContent.length} chars`,
      });

      // Research path updates session counters optimistically from the
      // `done` event's usage payload — re-fetching here would overwrite
      // it with a potentially stale snapshot if the server's research
      // telemetry hasn't been merged into /v1/savings yet.
      if (!deepResearch) {
        fetchSavings()
          .then((data) => useAppStore.getState().setSavings(data))
          .catch(() => {});
      }
    }
  }, [
    input,
    attachments,
    attachmentsHeld,
    pictureSupport.state,
    documentSupport.state,
    hint,
    selectedModel,
    modelUnavailable,
    modelLoading,
    addMessage,
    updateReply,
    setStreamState,
    resetStream,
    deepResearch,
    temperature,
    includeMemoryContext,
    maxTokens,
  ]);

  // A question asked on the Dashboard is sent as soon as its chat opens.
  useEffect(() => {
    if (takeSendRequest(draftKey(activeId))) void sendMessage();
  }, [activeId, sendMessage]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    const action = inputKeyAction({
      key: e.key,
      shiftKey: e.shiftKey,
      isComposing: e.nativeEvent.isComposing,
      keyCode: e.keyCode,
    });
    if (action === 'send') {
      e.preventDefault();
      sendMessage();
    } else if (action === 'leave') {
      // The draft stays; the page's single-key shortcuts work again.
      e.currentTarget.blur();
    }
  };

  // The send and stop buttons swap places when a reply starts or ends, and a
  // focused button that disappears takes the keyboard focus with it. A click
  // leaves the focus where it was; a key press on a button hands it to the box.
  const keepFocusOffButton = (e: React.MouseEvent<HTMLButtonElement>) => e.preventDefault();
  const focusBoxIfButtonFocused = (e: React.MouseEvent<HTMLButtonElement>) => {
    if (document.activeElement === e.currentTarget) textareaRef.current?.focus();
  };

  return (
    <div className="px-4 pb-4 pt-2" style={{ maxWidth: 'var(--chat-max-width)', margin: '0 auto', width: '100%' }}>
      <SaveNotice />
      {modelUnavailable && <p role="status" className="mb-2 text-sm">The selected model is not in the latest list.{' '}
        <button type="button" onClick={() => openModelPicker(true)} className="underline text-[var(--color-accent)] cursor-pointer">Choose a model</button>
      </p>}
      <div className="mb-2 flex flex-col gap-1">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setDeepResearch(!deepResearch)}
            disabled={streamState.isStreaming}
            aria-pressed={deepResearch}
            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs transition-colors cursor-pointer disabled:cursor-default disabled:opacity-50"
            style={{
              background: deepResearch ? 'var(--color-accent-subtle)' : 'transparent',
              border: `1px solid ${deepResearch ? 'var(--color-accent)' : 'var(--color-border)'}`,
              color: deepResearch ? 'var(--color-accent)' : 'var(--color-text-tertiary)',
            }}
            title={deepResearch ? 'Deep Research: on' : 'Deep Research: off'}
          >
            <Search size={12} />
            Deep Research
          </button>
        </div>
        {deepResearch && corpusSync.syncing && corpusSync.itemsSynced > 0 && (
          <div
            className="text-[11px] leading-snug"
            style={{ color: 'var(--color-text-tertiary)' }}
          >
            Searching over{' '}
            <span key={corpusSync.itemsSynced} className="sync-bump" style={{ color: 'var(--color-text-secondary)' }}>
              {corpusSync.itemsSynced.toLocaleString()}
            </span>{' '}
            items so far, still syncing.
          </div>
        )}
      </div>
      {[
        { reason: picturesNotSent, earlier: !pictures.length && 'The pictures above will not be sent. ' },
        // One reason can hold for both, such as a model that is not installed.
        { reason: documentsNotSent === picturesNotSent ? null : documentsNotSent, earlier: !documents.length && 'The files above will not be sent. ' },
      ].map(({ reason, earlier }, index) => reason && (
        <p key={index} role="status" className="mb-2 text-sm">
          {earlier}{reason}{' '}
          <button
            type="button"
            onClick={() => (deepResearch ? setDeepResearch(false) : openModelPicker(true))}
            className="underline text-[var(--color-accent)] cursor-pointer"
          >
            {deepResearch ? 'Turn it off' : 'Choose a model'}
          </button>
        </p>
      ))}
      <div
        className="focus-ring-within flex flex-wrap items-center gap-2 rounded-2xl px-4 py-3 transition-shadow"
        style={{
          background: 'var(--color-input-bg)',
          border: `1px ${dragging ? 'dashed var(--color-accent)' : 'solid var(--color-input-border)'}`,
          boxShadow: 'var(--shadow-sm)',
        }}
      >
        <DraftPictures
          pictures={pictures}
          adding={addingPictures}
          onRemove={(id) => {
            removePicture(id);
            textareaRef.current?.focus();
          }}
        />
        <DraftDocuments
          documents={documents}
          reading={readingFiles}
          onRemove={(id) => {
            removeDocument(id);
            textareaRef.current?.focus();
          }}
        />
        <textarea
          ref={textareaRef}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          onFocus={readyModel}
          onPaste={(e) => {
            const files = pastedFiles(e.clipboardData);
            if (!files) return;
            e.preventDefault();
            void add(files);
          }}
          placeholder={dragging ? 'Drop pictures or files to add them' : modelUnavailable ? 'Choose an available model to continue...' : selectedModel ? 'Message Koi-Jarvis...' : `Pick a model first (${modShortcutLabel('k')})...`}
          rows={1}
          aria-label="Message Koi-Jarvis"
          data-page-focus=""
          className="min-w-0 flex-1 bg-transparent outline-none resize-none text-sm leading-relaxed"
          style={{ color: 'var(--color-text)', maxHeight: '200px' }}
          aria-describedby={hint ? hintId : undefined}
        />
        <div className="flex items-center gap-1">
          <input
            ref={attachInputRef}
            type="file"
            accept={ATTACHABLE}
            multiple
            hidden
            onChange={(e) => {
              void add(Array.from(e.target.files ?? []));
              // Or choosing the same file again would do nothing.
              e.target.value = '';
              textareaRef.current?.focus();
            }}
          />
          <button
            type="button"
            onClick={() => attachInputRef.current?.click()}
            disabled={pictures.length >= PICTURES_MAX && documents.length >= DOCUMENTS_MAX}
            title={`Attach pictures or files (up to ${PICTURES_MAX} of each)`}
            aria-label="Attach pictures or files"
            className="p-2 rounded-xl transition-colors shrink-0 cursor-pointer disabled:opacity-30 disabled:cursor-default"
            style={{ color: 'var(--color-text-secondary)' }}
          >
            <Paperclip size={16} aria-hidden="true" />
          </button>
          <MicButton
            state={speechState}
            onClick={handleMicClick}
            disabled={micDisabled}
            reason={micReason}
          />
          {isCurrentChatStreaming ? (
            <button
              ref={stopRef}
              onMouseDown={keepFocusOffButton}
              onClick={(e) => {
                focusBoxIfButtonFocused(e);
                stopStreaming();
              }}
              className="p-2 rounded-xl transition-colors shrink-0 cursor-pointer"
              style={{ background: 'var(--color-error)', color: 'var(--color-on-accent)' }}
              title="Stop generating"
              aria-label="Stop generating"
            >
              <Square size={16} />
            </button>
          ) : (
            <button
              onMouseDown={keepFocusOffButton}
              onClick={(e) => {
                focusBoxIfButtonFocused(e);
                void sendMessage();
              }}
              disabled={replying || !hasDraft || !!attachmentsHeld || modelLoading || !selectedModel || modelUnavailable}
              title={selectedModel ? 'Send message' : `Pick a model first (${modShortcutLabel('k')})`}
              aria-label="Send message"
              className="p-2 rounded-xl transition-colors shrink-0 cursor-pointer disabled:opacity-30 disabled:cursor-default"
              style={{
                background: hasDraft ? 'var(--color-accent)' : 'var(--color-bg-tertiary)',
                color: hasDraft ? 'white' : 'var(--color-text-tertiary)',
              }}
            >
              <Send size={16} />
            </button>
          )}
        </div>
      </div>
      {/* A touch stronger than the secondary text colour, for 4.5:1 at this size in both themes. */}
      <div
        className="flex items-center justify-center mt-2 text-[11px]"
        style={{ color: 'color-mix(in srgb, var(--color-text-secondary) 80%, var(--color-text))' }}
      >
        {hint ? (
          <span id={hintId}>{hint}</span>
        ) : (
          <span>
            <kbd className="font-mono">Enter</kbd> to send &middot;{' '}
            <kbd className="font-mono">Shift+Enter</kbd> for new line
          </span>
        )}
      </div>
      <div role="status" className="sr-only">
        {held}
      </div>
      <div role="status" className="sr-only">
        {announcement}
      </div>
    </div>
  );
}

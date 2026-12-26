import type { ChatMessage, Conversation, ConversationStore, ConversationSummary } from '../types';
import { getBase } from './api';
import {
  ChatsError, deleteChat, listChats, readAllChats, readChat, replaceAllChats, saveChat, type ChatChanges, type ChatList,
} from './chats-api';
import { forgetDocuments } from './chat-documents';
import { forgetPictures } from './chat-pictures';
import { forgetInOldCopy, moveOldChats, needsMove, oldActiveId } from './old-chats';
import { keepUnsaved, leaveKept, sendKept } from './unsaved-chats';

/**
 * The chats, which the Jarvis server keeps. This page holds the list and the
 * chats it has opened. A change shows at once and is sent in the background;
 * until it has arrived it is tried again, and kept in browser storage in case
 * the page closes.
 */
export interface ChatsView {
  conversations: ConversationSummary[];
  activeId: string | null;
  messages: ChatMessage[];
  /** The list: `moving` while chats this browser kept are copied to Jarvis. */
  chatsStatus: 'loading' | 'moving' | 'ready' | 'unavailable';
  /** Why the list or the open chat could not be read, as a sentence. */
  chatsProblem: string;
  /** The messages of the open chat. */
  messagesStatus: 'ready' | 'loading' | 'failed';
  /**
   * What the user should know about saving: `waiting` is kept in this browser
   * and sent later, `page-only` is lost if the page closes, `deleted` means the
   * open chat was deleted elsewhere.
   */
  saveProblem: null | 'waiting' | 'page-only' | 'deleted';
}

/** What a list without chats says. */
export const CHATS_NOTE: Record<ChatsView['chatsStatus'], string> = {
  loading: 'Loading chats...',
  moving: 'Moving your chats from this browser to Jarvis...',
  ready: 'No chats yet',
  unavailable: 'Your chats cannot be shown right now.',
};

const ACTIVE_KEY = 'openjarvis-active-chat';
/** A growing reply is saved this often. */
const SAVE_EVERY = 1000;
/** A reply that another tab is writing is read again this often, until this long after its last words. */
const FOLLOW_EVERY = 3000;
const FOLLOW_FOR = 120_000;
const RETRY_FIRST = 2000;
const RETRY_LAST = 30_000;

interface Change {
  title: boolean;
  messages: Set<string>;
}

let publish: (view: Partial<ChatsView>) => void = () => {};

/** Which chats file answered last; empty until one did. */
let store = '';
/** See `tracesSince` of ChatList. */
let tracesSince = 0;
let address: string | null = null;
let status: ChatsView['chatsStatus'] = 'loading';
let list = new Map<string, ConversationSummary>();
/** Chats with their messages. */
const open = new Map<string, Conversation>();
/** Empty chats, which Jarvis is told of with their first message. */
const blank = new Set<string>();
/** Changed elsewhere since they were read. */
const stale = new Set<string>();
/** Deleted in another tab or browser while this page still showed them. */
const gone = new Set<string>();
/** Replies this page is writing. */
const writing = new Set<string>();
let activeId: string | null = null;
let failedId: string | null = null;
let problem = '';

const waiting = new Map<string, Change>();
let sending: { id: string; change: Change } | null = null;
let timer: { at: number; id: ReturnType<typeof setTimeout> } | null = null;
let retryIn = RETRY_FIRST;
let failing: false | 'waiting' | 'page-only' = false;
/**
 * Counts what this page changed on the server. An answer that was on its way
 * meanwhile may lack the change, so it is asked for again.
 */
let changes = 0;

function newestFirst(): ConversationSummary[] {
  return [...list.values()].sort((a, b) => b.updatedAt - a.updatedAt);
}

function messagesStatus(): ChatsView['messagesStatus'] {
  if (!activeId || open.has(activeId)) return 'ready';
  return failedId === activeId || status === 'unavailable' ? 'failed' : 'loading';
}

function show(): void {
  publish({
    conversations: newestFirst(),
    activeId,
    messages: (activeId && open.get(activeId)?.messages) || [],
    chatsStatus: status,
    chatsProblem: problem,
    messagesStatus: messagesStatus(),
    saveProblem: activeId && gone.has(activeId) ? 'deleted' : failing || null,
  });
}

/** Names the function that shows changes, and gives what to show first. */
export function connectChats(onChange: (view: Partial<ChatsView>) => void): ChatsView {
  publish = onChange;
  try {
    // Before Jarvis kept the chats, the open one was named next to them.
    const saved = localStorage.getItem(ACTIVE_KEY);
    activeId = saved === null ? oldActiveId() : saved || null;
  } catch {
    activeId = null;
  }
  return {
    conversations: [], activeId, messages: [], chatsStatus: status, chatsProblem: '',
    messagesStatus: messagesStatus(), saveProblem: null,
  };
}

function setActive(id: string | null): void {
  if (activeId && activeId !== id && gone.has(activeId)) forget(activeId);
  activeId = id;
  try {
    localStorage.setItem(ACTIVE_KEY, id ?? '');
  } catch {
    // The next visit opens another chat; nothing is lost.
  }
}

function forget(id: string): void {
  forgetPictures(id, open.get(id)?.messages ?? []);
  forgetDocuments(id, open.get(id)?.messages ?? []);
  list.delete(id);
  open.delete(id);
  blank.delete(id);
  gone.delete(id);
  stale.delete(id);
  waiting.delete(id);
}

function summaryOf({ messages, ...chat }: Conversation): ConversationSummary {
  return { ...chat, messageCount: messages.length };
}

/** `messages` with each of `newer` in place of the one with its ID, or at the end. */
function merge(messages: ChatMessage[], newer: ChatMessage[]): ChatMessage[] {
  const merged = [...messages];
  for (const message of newer) {
    const index = merged.findIndex((existing) => existing.id === message.id);
    if (index === -1) merged.push(message);
    else merged[index] = message;
  }
  return merged;
}

// ── Saving ──────────────────────────────────────────────────────────────

function changesOf(id: string, change: Change): ChatChanges | null {
  const chat = open.get(id);
  if (!chat) return null;
  return {
    ...(change.title ? { title: chat.title } : {}),
    model: chat.model,
    createdAt: chat.createdAt,
    updatedAt: chat.updatedAt,
    messages: chat.messages.filter((message) => change.messages.has(message.id)),
  };
}

function join(a: Change, b: Change | undefined): Change {
  return b ? { title: a.title || b.title, messages: new Set([...a.messages, ...b.messages]) } : a;
}

function unsaved(): Map<string, Change> {
  const all = new Map(waiting);
  if (sending) all.set(sending.id, join(sending.change, all.get(sending.id)));
  return all;
}

/** Keeps what has not arrived yet in browser storage; also when the page closes. */
function keepUnsavedChats(): boolean {
  const kept: Record<string, ChatChanges> = {};
  for (const [id, change] of unsaved()) {
    const body = changesOf(id, change);
    if (body) kept[id] = body;
  }
  return keepUnsaved(store, kept);
}

function sendWithin(ms: number): void {
  const at = Date.now() + ms;
  if (timer && timer.at <= at) return;
  if (timer) clearTimeout(timer.id);
  timer = { at, id: setTimeout(() => { timer = null; void sendChanges(); }, ms) };
}

function changed(id: string, change: Change, within: number): void {
  waiting.set(id, join(change, waiting.get(id)));
  sendWithin(within);
}

/** Sends everything that waits. */
async function sendChanges(): Promise<void> {
  if (sending) return;
  let failed = false;
  for (const id of [...waiting.keys()]) {
    const change = waiting.get(id);
    const body = change && changesOf(id, change);
    waiting.delete(id);
    if (!change || !body) continue;
    sending = { id, change };
    try {
      await saveChat(id, body);
      changes += 1;
    } catch (error) {
      const code = error instanceof ChatsError ? error.status : 0;
      if (code === 410) {
        waiting.delete(id);
        if (open.has(id)) gone.add(id);
        list.delete(id);
        if (activeId !== id) forget(id);
      } else {
        failed = true;
        waiting.set(id, join(change, waiting.get(id)));
        // Without an answer the others would not arrive either.
        if (code === 0) break;
      }
    } finally {
      sending = null;
    }
  }
  const kept = keepUnsavedChats() || !failed;
  const before = failing;
  failing = failed && (kept ? 'waiting' : 'page-only');
  if (failed) {
    sendWithin(retryIn);
    retryIn = Math.min(retryIn * 2, RETRY_LAST);
  } else {
    retryIn = RETRY_FIRST;
    if (waiting.size) sendWithin(SAVE_EVERY);
  }
  if (failing !== before || gone.size) show();
}

const reason = (error: unknown) => (error instanceof ChatsError ? error.message : 'Jarvis did not answer as expected.');

// ── Loading ─────────────────────────────────────────────────────────────

/** Whether this page has something of the chat that Jarvis may not have. */
function ownWork(id: string): boolean {
  return blank.has(id) || waiting.has(id) || sending?.id === id;
}

/**
 * What to add when chats are deleted, the oldest begun at `earliest`: Jarvis
 * cannot find the traces of requests made before it noted the chat with each.
 */
export function olderTracesNote(earliest: number): string {
  if (!tracesSince || earliest >= tracesSince) return '';
  const day = new Date(tracesSince).toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' });
  return ` Traces from before ${day} stay, because they do not say which chat they are from.`;
}

function apply(answer: ChatList): void {
  tracesSince = answer.tracesSince ?? 0;
  const next = new Map(answer.chats.map((chat) => [chat.id, chat] as const));
  for (const [id, chat] of open) {
    const there = next.get(id);
    // A restored backup brings deleted chats back.
    if (gone.has(id) && !(there && gone.delete(id))) continue;
    // Read again in any case: after this page wrote in the chat, a change
    // another tab made to a message no longer shows in the time or the count.
    if (there) stale.add(id);
    if (ownWork(id)) {
      if (!there || there.updatedAt <= chat.updatedAt) next.set(id, summaryOf(chat));
    } else if (!there) {
      // Deleted elsewhere. The one on screen stays until another is opened.
      if (id === activeId) gone.add(id);
      else forget(id);
    }
  }
  list = next;
  // Also notes for the next visit which chat an older copy had open.
  setActive(activeId && (next.has(activeId) || gone.has(activeId)) ? activeId : null);
}

let reading: string | null = null;
let following: ReturnType<typeof setTimeout> | null = null;

/**
 * Reads the open chat again soon if another tab seems to be writing a reply in
 * it. `changedAt` is when Jarvis last heard of the chat.
 */
function follow(id: string, changedAt: number): void {
  if (following) clearTimeout(following);
  following = null;
  const others = open.get(id)?.messages.some((message) => message.outcome?.kind === 'unfinished' && !writing.has(message.id));
  if (!others || Date.now() - changedAt > FOLLOW_FOR) return;
  following = setTimeout(() => {
    following = null;
    if (activeId !== id || status !== 'ready') return;
    // A tab nobody looks at reads again when it is shown.
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
    stale.add(id);
    void readActive();
  }, FOLLOW_EVERY);
}

async function readActive(): Promise<void> {
  const id = activeId;
  if (!id || gone.has(id) || blank.has(id) || reading === id) return;
  if (open.has(id) && !stale.has(id)) return;
  reading = id;
  failedId = null;
  try {
    let chat: Conversation;
    let before: number;
    do {
      before = changes;
      chat = await readChat(id);
    } while (before !== changes);
    stale.delete(id);
    const mine = open.get(id);
    const change = unsaved().get(id);
    const own = mine && change ? mine.messages.filter((message) => change.messages.has(message.id)) : [];
    if (!gone.has(id) && list.has(id)) {
      // Messages that did not change stay the same objects, and are not drawn again.
      const had = new Map(mine?.messages.map((message) => [message.id, message]));
      const same = (message: ChatMessage) => {
        const old = had.get(message.id);
        return old && JSON.stringify(old) === JSON.stringify(message) ? old : message;
      };
      const merged = { ...chat, messages: merge(chat.messages.map(same), own), updatedAt: Math.max(chat.updatedAt, own.length && mine ? mine.updatedAt : 0) };
      open.set(id, merged);
      list.set(id, summaryOf(merged));
      follow(id, chat.updatedAt);
    }
  } catch (error) {
    if (error instanceof ChatsError && error.status === 404) {
      if (!ownWork(id)) {
        forget(id);
        if (activeId === id) setActive(null);
      }
    } else if (!open.has(id)) {
      failedId = id;
      problem = reason(error);
    }
  } finally {
    if (reading === id) reading = null;
  }
  show();
}

/** Forgets what belongs to the chats file this page showed before. */
function leaveServer(): void {
  keepUnsavedChats();
  leaveKept();
  waiting.clear();
  open.clear();
  blank.clear();
  gone.clear();
  stale.clear();
  list = new Map();
  store = '';
  status = 'loading';
  failing = false;
  changes += 1;
}

let loading: Promise<MoveResult | null> | null = null;
let loadRetry: ReturnType<typeof setTimeout> | null = null;
let loadRetryIn = RETRY_FIRST;

export interface MoveResult {
  moved: number;
  /** Titles of chats Jarvis did not accept. */
  refused: string[];
}

let tellMoved: (result: MoveResult) => void = () => {};

/** Names the function that is told when chats were moved, also after a later try. */
export function onChatsMoved(listener: (result: MoveResult) => void): void {
  tellMoved = listener;
}

/**
 * Sends what this browser still has, then shows the list Jarvis gives. Asks
 * again if something changed on the way.
 */
async function readList(): Promise<MoveResult | null> {
  let result: MoveResult | null = null;
  let answer: ChatList;
  let before: number;
  do {
    before = changes;
    answer = await listChats();
    // Another file answers, for example because Jarvis was started with another data folder.
    if (store && answer.store !== store) leaveServer();
    if (!store) {
      store = answer.store;
      if (await sendKept(store)) changes += 1;
    }
    const file = store + (answer.restored ?? '');
    if (!result && needsMove(file)) {
      status = 'moving';
      show();
      result = await moveOldChats(file);
      changes += 1;
    }
  } while (before !== changes);
  apply(answer);
  return result;
}

async function load(): Promise<MoveResult | null> {
  const from = getBase();
  if (address !== null && address !== from) leaveServer();
  address = from;
  if (loadRetry) clearTimeout(loadRetry);
  loadRetry = null;
  let result: MoveResult | null = null;
  try {
    result = await readList();
    status = 'ready';
    loadRetryIn = RETRY_FIRST;
    show();
    if (result) tellMoved(result);
    await readActive();
  } catch (error) {
    // Chats already on screen stay; an empty list needs an explanation.
    if (status !== 'ready') {
      problem = reason(error);
      status = 'unavailable';
      store = '';
      loadRetry = setTimeout(() => { void loadChats(); }, loadRetryIn);
      loadRetryIn = Math.min(loadRetryIn * 2, RETRY_LAST);
    }
    show();
  }
  return result;
}

/**
 * Brings the page up to date with Jarvis, and moves chats this browser still
 * keeps. Resolves to what was moved, or null if nothing was.
 */
export function loadChats(): Promise<MoveResult | null> {
  if (loading && address === getBase()) return loading;
  const run: Promise<MoveResult | null> = (loading ?? Promise.resolve(null))
    .then(load)
    .finally(() => { if (loading === run) loading = null; });
  loading = run;
  return run;
}

/** Tries again at once, for a button. */
export function retryChats(): void {
  failedId = null;
  if (status === 'unavailable') status = 'loading';
  show();
  if (status === 'ready') void readActive();
  else void loadChats();
}

/** A reply is finished, so the rest of it need not wait. */
export function saveNow(): void {
  if (waiting.size) sendWithin(0);
}

/** The page may close now: sends what waits, and keeps it in case that fails. */
export function leavePage(): void {
  keepUnsavedChats();
  void sendChanges();
}

// ── Changing ────────────────────────────────────────────────────────────

export function createChat(id: string, model: string): void {
  const now = Date.now();
  const chat: Conversation = { id, title: 'New chat', createdAt: now, updatedAt: now, model, messages: [] };
  open.set(id, chat);
  blank.add(id);
  list.set(id, summaryOf(chat));
  setActive(id);
  show();
}

export function selectChat(id: string): void {
  setActive(id);
  show();
  void readActive();
}

/** Every change counts as later than the last one, even if the clock was set back. */
const laterThan = (moment: number) => Math.max(Date.now(), moment + 1);

function titleFor(message: ChatMessage): string {
  if (!message.content) return message.documentNames?.[0] ?? (message.pictureCount ? 'Picture' : 'New chat');
  const start = Array.from(message.content.slice(0, 100)).slice(0, 50).join('');
  return start + (message.content.length > start.length ? '...' : '');
}

/** False if the chat is not loaded or was deleted. */
export function addChatMessage(id: string, message: ChatMessage): boolean {
  const chat = open.get(id);
  if (!chat || gone.has(id)) return false;
  const titled = message.role === 'user' && chat.title === 'New chat';
  const next = {
    ...chat,
    title: titled ? titleFor(message) : chat.title,
    updatedAt: laterThan(chat.updatedAt),
    messages: [...chat.messages, message],
  };
  open.set(id, next);
  blank.delete(id);
  if (message.outcome?.kind === 'unfinished') writing.add(message.id);
  list.set(id, summaryOf(next));
  changed(id, { title: titled, messages: new Set([message.id]) }, 0);
  show();
  return true;
}

/**
 * Changes one reply, which need not be the last message: another tab may have
 * added to the chat. The other messages stay the same objects.
 */
export function changeReply(id: string, messageId: string, update: Partial<ChatMessage>): void {
  const chat = open.get(id);
  const reply = chat?.messages.find((message) => message.id === messageId);
  if (!chat || reply?.role !== 'assistant') return;
  const message = { ...reply, ...update };
  if (message.outcome?.kind !== 'unfinished') writing.delete(messageId);
  const next = { ...chat, updatedAt: laterThan(chat.updatedAt), messages: chat.messages.map((m) => (m === reply ? message : m)) };
  open.set(id, next);
  if (list.has(id)) list.set(id, summaryOf(next));
  if (!gone.has(id)) changed(id, { title: false, messages: new Set([message.id]) }, SAVE_EVERY);
  if (activeId === id) publish({ messages: next.messages });
}

/** Deletes a chat for good. False if Jarvis did not confirm it; then the chat is still there. */
export async function removeChat(id: string): Promise<boolean> {
  if (!blank.has(id)) {
    try {
      await deleteChat(id);
    } catch {
      return false;
    }
    changes += 1;
    forgetInOldCopy([id]);
  }
  forget(id);
  keepUnsavedChats();
  if (activeId === id) setActive(newestFirst()[0]?.id ?? null);
  show();
  void readActive();
  return true;
}

/** Puts the chats of a file in place of all chats. Throws if Jarvis did not accept them. */
export async function replaceChats(file: ConversationStore): Promise<void> {
  const before = [...list.keys()];
  const chats = Object.values(file.conversations).map((chat) => ({
    ...chat, createdAt: Math.trunc(chat.createdAt), updatedAt: Math.trunc(chat.updatedAt),
  }));
  await replaceAllChats(chats);
  changes += 1;
  forgetInOldCopy(before);
  for (const id of new Set([...before, ...open.keys()])) forget(id);
  keepUnsavedChats();
  for (const chat of chats) {
    open.set(chat.id, chat);
    list.set(chat.id, summaryOf(chat));
  }
  setActive(file.activeId);
  show();
}

/** Every chat, with what has not reached Jarvis yet, in the format of an export. */
export async function allChats(): Promise<ConversationStore> {
  const answer = await readAllChats();
  const conversations = Object.fromEntries(answer.chats.map((chat) => [chat.id, chat]));
  for (const [id, change] of unsaved()) {
    const mine = open.get(id);
    if (!mine) continue;
    const own = mine.messages.filter((message) => change.messages.has(message.id));
    const there = conversations[id];
    conversations[id] = { ...mine, messages: there ? merge(there.messages, own) : mine.messages };
  }
  return { version: 1, conversations, activeId: activeId && conversations[activeId] ? activeId : null };
}

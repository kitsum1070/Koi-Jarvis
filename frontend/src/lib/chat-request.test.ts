import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  abortChatRequest,
  beginChatRequest,
  chatRequestRunning,
  endChatRequest,
  subscribeChatRequest,
  type ChatRequest,
} from './chat-request';

const started: ChatRequest[] = [];
function begin(): ChatRequest | null {
  const request = beginChatRequest();
  if (request) started.push(request);
  return request;
}

afterEach(() => {
  for (const request of started.splice(0)) endChatRequest(request);
});

describe('one chat reply at a time', () => {
  it('refuses a second request while the first is running', () => {
    const first = begin();
    expect(first).not.toBeNull();
    expect(chatRequestRunning()).toBe(true);
    expect(begin()).toBeNull();

    endChatRequest(first!);
    expect(chatRequestRunning()).toBe(false);
    expect(begin()).not.toBeNull();
  });

  it('keeps a stopped request running until it has finished', () => {
    const first = begin()!;
    abortChatRequest();

    expect(first.controller.signal.aborted).toBe(true);
    // The stopped reply still has to save its last words.
    expect(begin()).toBeNull();

    endChatRequest(first);
    expect(begin()).not.toBeNull();
  });

  it('ignores the late end of an older request', () => {
    const first = begin()!;
    endChatRequest(first);
    const second = begin()!;

    endChatRequest(first);
    expect(chatRequestRunning()).toBe(true);
    expect(begin()).toBeNull();

    endChatRequest(second);
    expect(chatRequestRunning()).toBe(false);
  });

  it('tells subscribers when a request starts and when it ends, not when it is stopped', () => {
    const listener = vi.fn();
    const off = subscribeChatRequest(listener);
    const first = begin()!;
    expect(listener).toHaveBeenCalledTimes(1);

    abortChatRequest();
    expect(listener).toHaveBeenCalledTimes(1);

    endChatRequest(first);
    expect(listener).toHaveBeenCalledTimes(2);
    endChatRequest(first);
    expect(listener).toHaveBeenCalledTimes(2);

    off();
    begin();
    expect(listener).toHaveBeenCalledTimes(2);
  });

  it('does nothing when stopping with no request running', () => {
    expect(() => abortChatRequest()).not.toThrow();
    expect(chatRequestRunning()).toBe(false);
  });
});

describe('a page that closes', () => {
  it('is known as closing from the moment it is hidden for good, until it is shown again', async () => {
    const page = new EventTarget();
    vi.stubGlobal('window', page);
    vi.resetModules();
    const { pageClosing } = await import('./chat-request');
    expect(pageClosing()).toBe(false);
    page.dispatchEvent(new Event('pagehide'));
    expect(pageClosing()).toBe(true);
    page.dispatchEvent(new Event('pageshow'));
    expect(pageClosing()).toBe(false);
    vi.unstubAllGlobals();
  });
});

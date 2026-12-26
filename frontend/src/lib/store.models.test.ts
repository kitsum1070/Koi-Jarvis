import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ModelInfo } from '../types';

class MemoryStorage {
  private store = new Map<string, string>();

  getItem(key: string): string | null {
    return this.store.get(key) ?? null;
  }

  setItem(key: string, value: string): void {
    this.store.set(key, String(value));
  }
}

const model = (id: string): ModelInfo => ({
  id,
  object: 'model',
  created: 0,
  owned_by: 'openjarvis',
});

beforeEach(() => {
  vi.resetModules();
  (globalThis as unknown as { localStorage: MemoryStorage }).localStorage =
    new MemoryStorage();
});

afterEach(() => {
  (globalThis as unknown as { localStorage?: MemoryStorage }).localStorage =
    undefined;
});

describe('setModels', () => {
  it('uses the server default regardless of response order', async () => {
    const { useAppStore } = await import('./store');
    const info = { model: 'second', agent: null, engine: 'test' };
    useAppStore.getState().setModels([model('first'), model('second')]);
    useAppStore.getState().setServerInfo(info);
    expect(useAppStore.getState().selectedModel).toBe('second');
    useAppStore.getState().setServerInfo(null);
    useAppStore.getState().setModels([]);
    useAppStore.getState().setServerInfo(info);
    useAppStore.getState().setModels([model('first'), model('second')]);
    expect(useAppStore.getState().selectedModel).toBe('second');
  });

  it('keeps a deliberate selection when the list refreshes', async () => {
    const { useAppStore } = await import('./store');
    useAppStore.getState().setModels([model('first'), model('second')]);
    useAppStore.getState().setSelectedModel('first');
    useAppStore.getState().setServerInfo({ model: 'second', agent: null, engine: 'test' });
    useAppStore.getState().setModels([model('second')]);
    expect(useAppStore.getState().selectedModel).toBe('first');
    expect(useAppStore.getState().selectedModelExplicit).toBe(true);
  });
  it('does not select an embedding-only model', async () => {
    const { useAppStore } = await import('./store');

    useAppStore.getState().setModels([model('nomic-embed-text')]);

    expect(useAppStore.getState().selectedModel).toBe('');
  });

  it('clears a missing selection when no chat fallback exists', async () => {
    const { useAppStore } = await import('./store');
    useAppStore.getState().setSelectedModel('deleted-chat-model');

    useAppStore.getState().setModels([model('nomic-embed-text')]);

    expect(useAppStore.getState().selectedModel).toBe('');
  });

  it('replaces an embedding selection with an available chat model', async () => {
    const { useAppStore } = await import('./store');
    useAppStore.getState().setSelectedModel('all-minilm:latest');

    useAppStore.getState().setModels([
      model('all-minilm:latest'),
      model('qwen3.5:4b'),
    ]);

    expect(useAppStore.getState().selectedModel).toBe('qwen3.5:4b');
  });
});

import { beforeEach, describe, expect, it, vi } from 'vitest';

const preloadModel = vi.hoisted(() => vi.fn<(model: string, owner?: string) => Promise<void>>());
const state = vi.hoisted(() => ({ current: {} as Record<string, unknown> }));
vi.mock('./api', () => ({ preloadModel }));
vi.mock('./store', () => ({ useAppStore: { getState: () => state.current } }));

const MINUTE = 60_000;

describe('getting the model ready', () => {
  let readyModel: () => void;

  beforeEach(async () => {
    vi.resetModules();
    vi.useFakeTimers();
    preloadModel.mockReset().mockResolvedValue(undefined);
    state.current = { selectedModel: 'm', modelLoading: false, models: [{ id: 'm', owned_by: 'ollama' }] };
    ({ readyModel } = await import('./ready-model'));
  });

  it('asks once, and again after a while or for another model', () => {
    readyModel();
    readyModel();
    expect(preloadModel.mock.calls).toEqual([['m', 'ollama']]);
    vi.advanceTimersByTime(6 * MINUTE);
    readyModel();
    state.current.selectedModel = 'n';
    readyModel();
    expect(preloadModel.mock.calls.map(([model]) => model)).toEqual(['m', 'm', 'n']);
  });

  it('tries again after a failure', async () => {
    preloadModel.mockRejectedValueOnce(new Error('not running'));
    readyModel();
    await vi.advanceTimersByTimeAsync(0);
    readyModel();
    expect(preloadModel).toHaveBeenCalledTimes(2);
  });

  it('leaves it alone without a model, or while a change of model loads one', () => {
    state.current.modelLoading = true;
    readyModel();
    state.current = { selectedModel: '', modelLoading: false, models: [] };
    readyModel();
    expect(preloadModel).not.toHaveBeenCalled();
  });
});

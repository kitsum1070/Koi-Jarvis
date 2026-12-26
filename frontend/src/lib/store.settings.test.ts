import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const storage = {
  getItem: vi.fn<(key: string) => string | null>(),
  setItem: vi.fn<(key: string, value: string) => void>(),
};

beforeEach(() => {
  vi.resetModules();
  vi.resetAllMocks();
  storage.getItem.mockReturnValue(null);
  vi.stubGlobal('localStorage', storage);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('browser preferences', () => {
  it('persists a change before updating the visible settings', async () => {
    const { useAppStore } = await import('./store');
    useAppStore.getState().updateSettings({ theme: 'dark' });
    expect(useAppStore.getState().settings.theme).toBe('dark');
    expect(storage.setItem).toHaveBeenCalledWith(
      'openjarvis-settings',
      expect.stringContaining('"theme":"dark"'),
    );
  });

  it('keeps the previous preference when browser storage fails', async () => {
    const { useAppStore } = await import('./store');
    const previous = useAppStore.getState().settings;
    storage.setItem.mockImplementation(() => { throw new Error('Storage unavailable'); });
    expect(() => useAppStore.getState().updateSettings({ theme: 'dark' })).toThrow('Storage unavailable');
    expect(useAppStore.getState().settings).toBe(previous);
  });

  it('remembers which parts of the page are open, and opens them even when it cannot', async () => {
    const { useAppStore } = await import('./store');
    expect(useAppStore.getState().settings.systemPanelOpen).toBe(false);
    useAppStore.getState().togglePart('systemPanelOpen');
    expect(storage.setItem).toHaveBeenCalledWith('openjarvis-settings', expect.stringContaining('"systemPanelOpen":true'));
    storage.setItem.mockImplementation(() => { throw new Error('Storage unavailable'); });
    useAppStore.getState().togglePart('morePagesOpen');
    expect(useAppStore.getState().settings).toMatchObject({ systemPanelOpen: true, morePagesOpen: true });
  });

  const loaded = async (saved: object | null) => {
    storage.getItem.mockReturnValue(saved && JSON.stringify(saved));
    const { temperature, maxTokens } = (await import('./store')).useAppStore.getState().settings;
    return { temperature, maxTokens };
  };

  it('leaves the reply settings to the server until one is chosen', async () => {
    expect(await loaded(null)).toEqual({ temperature: null, maxTokens: null });
  });

  it('treats the old starting values as not chosen, and keeps chosen ones', async () => {
    expect(await loaded({ temperature: 0.7, maxTokens: 4096 })).toEqual({ temperature: null, maxTokens: null });
    vi.resetModules();
    expect(await loaded({ temperature: 1.2, maxTokens: 32768 })).toEqual({ temperature: 1.2, maxTokens: 16384 });
  });

  it('keeps those same values when they were chosen later', async () => {
    expect(await loaded({ version: 2, temperature: 0.7, maxTokens: 4096 })).toEqual({ temperature: 0.7, maxTokens: 4096 });
  });
});

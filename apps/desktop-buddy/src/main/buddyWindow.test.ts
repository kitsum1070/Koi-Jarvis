import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_SETTINGS } from '@shared/types';

const h = vi.hoisted(() => ({
  calls: [] as string[],
  focused: false,
  events: new Map<string, () => void>(),
  ui: {} as Record<string, unknown>,
}));

/** A window that records what could give it the keyboard. */
class FakeWindow {
  webContents = { send: vi.fn(), on: vi.fn() };
  bounds = { x: 0, y: 0, width: 0, height: 0 };
  once = (name: string, fn: () => void) => void h.events.set(name, fn);
  on = vi.fn();
  setMenu = vi.fn();
  setAlwaysOnTop = vi.fn();
  isMinimized = () => false;
  isFocused = () => h.focused;
  getBounds = () => this.bounds;
  getSize = () => [this.bounds.width, this.bounds.height];
  setBounds = (b: typeof this.bounds) => void (this.bounds = b);
  show = () => void h.calls.push('show');
  showInactive = () => void h.calls.push('showInactive');
  moveTop = () => void h.calls.push('moveTop');
  focus = () => void h.calls.push('focus');
  destroy = vi.fn();
}

const display = { workArea: { x: 0, y: 0, width: 1920, height: 1040 }, scaleFactor: 1 };
vi.mock('electron', () => ({
  BrowserWindow: FakeWindow,
  screen: {
    getDisplayNearestPoint: () => display,
    getPrimaryDisplay: () => display,
    getAllDisplays: () => [display],
  },
}));
vi.mock('./context', () => ({ store: { get: () => DEFAULT_SETTINGS, update: vi.fn() } }));
vi.mock('./lyrics', () => ({ startLyrics: vi.fn(), stopLyrics: vi.fn() }));
vi.mock('./lyricsWindow', () => ({
  destroyLyricsWindow: vi.fn(),
  keepLyricsOnTop: vi.fn(),
  syncLyricsWindow: vi.fn(),
}));
vi.mock('./settingsWindow', () => ({
  closeSettings: vi.fn(),
  settingsBackOnScreen: vi.fn(),
  settingsFollowHer: vi.fn(),
  settingsMayClose: vi.fn(),
}));
vi.mock('./ui', () => ({
  broadcastSettings: vi.fn(),
  faceOn: () => 128,
  loadPage: vi.fn(),
  PRELOAD: {},
  reloadWhenCrashed: vi.fn(),
  scale: () => 4,
  ui: h.ui,
  workAreas: () => [display.workArea],
}));

const { createWindow, recreateWindow, summon } = await import('./buddyWindow');

/** What her window did once its page had loaded. */
function loaded(): string[] {
  h.calls.length = 0;
  h.events.get('ready-to-show')?.();
  return [...h.calls];
}

beforeEach(() => {
  h.calls.length = 0;
  h.focused = false;
  Object.assign(h.ui, { win: null, hiddenByUser: false, shown: false, anchor: { x: 0, y: 0 } });
});

describe('who has the keyboard', () => {
  it('stays with the app being used when a reminder brings her back', () => {
    createWindow();
    h.calls.length = 0;
    summon(false);
    expect(h.calls).toEqual(['showInactive', 'moveTop']);
  });

  it('comes to her message box when the user brings her back', () => {
    createWindow();
    h.calls.length = 0;
    summon();
    expect(h.calls).toEqual(['show', 'moveTop', 'focus']);
  });

  it('goes to a window made again only if the old one had it', () => {
    createWindow();
    expect(loaded()).toEqual(['show']);
    recreateWindow();
    expect(loaded()).toEqual(['showInactive']);
    h.focused = true;
    recreateWindow();
    expect(loaded()).toEqual(['show']);
  });
});

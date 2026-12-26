import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_LOOK, type LyricsLook } from '@shared/lyricsLook';
import type { Box } from '@shared/placement';
import { nameScreens } from '@shared/screens';

const h = vi.hoisted(() => ({
  ui: {} as Record<string, unknown>,
  look: {} as LyricsLook,
  displays: [] as { id: number; label: string; bounds: Box; workArea: Box }[],
  /** The size Windows leaves a window at after its first move to a monitor with other scaling. */
  rescaled: null as { width: number; height: number } | null,
}));

class FakeWindow {
  webContents = { on: vi.fn() };
  destroy = vi.fn();
  constructor(public bounds: Box) {}
  getBounds = () => this.bounds;
  setBounds = (b: Box) => {
    this.bounds = { ...b, ...h.rescaled };
    h.rescaled = null;
  };
  setMenu = vi.fn();
  setAlwaysOnTop = vi.fn();
  setIgnoreMouseEvents = vi.fn();
  once = vi.fn();
  on = vi.fn();
}

const display = (id: number, label: string, area: Box) => ({
  id,
  label,
  bounds: area,
  workArea: area,
});
const right = display(1, 'VA249', { x: 0, y: 0, width: 1536, height: 864 });
const left = display(2, '', { x: -1098, y: 88, width: 1098, height: 618 });

vi.mock('electron', () => ({
  BrowserWindow: FakeWindow,
  screen: { getAllDisplays: () => h.displays, getDisplayNearestPoint: () => right },
}));
vi.mock('./context', () => ({ store: { get: () => ({ lyricsLook: h.look }) } }));
vi.mock('./ui', () => ({
  loadPage: vi.fn(),
  PRELOAD: {},
  reloadWhenCrashed: vi.fn(),
  screens: () => nameScreens(h.displays, 1),
  ui: h.ui,
}));

const { syncLyricsWindow } = await import('./lyricsWindow');

/** The monitor the whole lyrics window is on. */
function shownOn(): number | undefined {
  const b = (h.ui['lyricsWin'] as FakeWindow).bounds;
  return h.displays.find(
    ({ workArea: a }) =>
      b.x >= a.x &&
      b.x + b.width <= a.x + a.width &&
      b.y >= a.y &&
      b.y + b.height <= a.y + a.height,
  )?.id;
}

beforeEach(() => {
  h.displays = [right, left];
  h.look = { ...DEFAULT_LOOK, screen: 'monitor', monitor: { id: 2, name: 'Left screen' } };
  Object.assign(h.ui, { win: {}, shown: true, hiddenByUser: false, lyricsWin: null });
});

describe('the monitor the lyrics are on', () => {
  it('is the chosen one, and changes at once with the choice', () => {
    syncLyricsWindow();
    expect(shownOn()).toBe(2);
    h.look = { ...DEFAULT_LOOK };
    syncLyricsWindow();
    expect(shownOn()).toBe(1);
  });

  it("is Koi's while the chosen one is unplugged", () => {
    syncLyricsWindow();
    h.displays = [right];
    syncLyricsWindow();
    expect(shownOn()).toBe(1);
    h.displays = [right, left];
    syncLyricsWindow();
    expect(shownOn()).toBe(2);
  });

  it('keeps the size of the lyrics when Windows rescales the window', () => {
    h.look = { ...DEFAULT_LOOK };
    syncLyricsWindow();
    const { width, height } = (h.ui['lyricsWin'] as FakeWindow).bounds;
    h.look = { ...DEFAULT_LOOK, screen: 'monitor', monitor: { id: 2, name: 'Left screen' } };
    h.rescaled = { width: 700, height: 460 };
    syncLyricsWindow();
    expect((h.ui['lyricsWin'] as FakeWindow).bounds).toMatchObject({ width, height });
  });
});

import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Box } from '@shared/placement';

const h = vi.hoisted(() => ({
  ui: {} as Record<string, unknown>,
  saved: null as { x: number; y: number } | null,
}));

class FakeWindow {
  webContents = { send: vi.fn(), on: vi.fn() };
  bounds: Box = { x: 0, y: 0, width: 0, height: 0 };
  on = vi.fn();
  setMenu = vi.fn();
  setAlwaysOnTop = vi.fn();
  hide = vi.fn();
  focus = vi.fn();
  getBounds = () => this.bounds;
  getSize = () => [this.bounds.width, this.bounds.height];
  setBounds = (b: Box) => void (this.bounds = b);
}

const main = { id: 1, workArea: { x: 0, y: 0, width: 1536, height: 864 }, scaleFactor: 1.25 };
const left = { id: 2, workArea: { x: -1098, y: 88, width: 1098, height: 618 }, scaleFactor: 1.75 };
vi.mock('electron', () => ({
  BrowserWindow: FakeWindow,
  screen: { getDisplayNearestPoint: (p: { x: number }) => (p.x < 0 ? left : main) },
}));
vi.mock('./context', () => ({
  store: { get: () => ({ settingsPosition: h.saved }), update: vi.fn() },
}));
vi.mock('./ui', () => ({
  faceOn: () => 72,
  loadPage: vi.fn(),
  PRELOAD: {},
  reloadWhenCrashed: vi.fn(),
  ui: h.ui,
}));

const { closeSettings, openSettings, settingsFollowHer } = await import('./settingsWindow');

const onMain = { x: 1165, y: 811 };
const onLeft = { x: -300, y: 600 };
const panel = () => (h.ui.settingsWin as FakeWindow).bounds;
const isOn = (d: typeof main) =>
  panel().x >= d.workArea.x && panel().x + panel().width <= d.workArea.x + d.workArea.width;

beforeEach(() => {
  closeSettings(false);
  h.saved = { x: 730, y: 99 };
  Object.assign(h.ui, { win: new FakeWindow(), settingsWin: null, anchor: onMain });
});

describe('the display settings are on', () => {
  it('is hers, though they were last put on another', () => {
    h.ui.anchor = onLeft;
    openSettings();
    expect(isOn(left)).toBe(true);
    closeSettings(false);
    h.ui.anchor = onMain;
    openSettings();
    expect(panel()).toMatchObject({ x: 730, y: 99 });
  });

  it('changes with hers while they are open', () => {
    openSettings();
    h.ui.anchor = onLeft;
    settingsFollowHer();
    expect(isOn(left)).toBe(true);
  });

  it('stays the one they were dragged to while she stays on hers', () => {
    openSettings();
    const dragged = { ...panel(), x: -900, y: 100 };
    (h.ui.settingsWin as FakeWindow).bounds = dragged;
    h.ui.anchor = { x: 400, y: 700 };
    settingsFollowHer();
    expect(panel()).toEqual(dragged);
  });

  it('does not change while they are closed', () => {
    openSettings();
    closeSettings(false);
    const before = panel();
    h.ui.anchor = onLeft;
    settingsFollowHer();
    expect(panel()).toEqual(before);
  });
});

import { describe, expect, it } from 'vitest';
import {
  anchorFrom,
  boundsAt,
  buddyHeight,
  clampAnchor,
  clampInto,
  cornerAnchor,
  faceSize,
  FOOT_ROOM,
  placement,
  SETTINGS_PANEL,
  settingsBounds,
  TALL_SHARE,
  usableAnchor,
  windowSize,
} from './placement';
import {
  buddyWindowSize,
  clampSpriteScale,
  crispScale,
  DEFAULT_SPRITE_SCALE,
  MAX_SPRITE_SCALE,
  MIN_SPRITE_SCALE,
  stepScale,
} from './types';

const area = { x: 0, y: 0, width: 1920, height: 1040 };
const second = { x: 1920, y: 0, width: 2560, height: 1400 };
const face = faceSize(4, 1);

describe('placement', () => {
  it('keeps her feet in place when she grows or shrinks', () => {
    const anchor = { x: 900, y: 1000 };
    for (const scale of [1.5, 2, 4, 6.25, 8]) {
      const b = boundsAt(anchor, scale);
      expect(b.y + b.height).toBe(1000 + FOOT_ROOM);
      expect(Math.abs(b.x + b.width / 2 - 900)).toBeLessThanOrEqual(1);
      const p = placement(anchor, scale, 0, area, faceSize(scale, 1));
      expect(anchorFrom(p.bounds, p.feet)).toEqual(anchor);
    }
  });

  it('starts in the bottom-right corner with her face against it', () => {
    const anchor = cornerAnchor(area, face);
    expect(clampAnchor(anchor, area, face)).toEqual(anchor);
    expect(area.width - (anchor.x + face / 2)).toBeLessThan(20);
    expect(area.height - anchor.y).toBeLessThan(10);
    const p = placement(anchor, 4, buddyHeight(anchor, area, 4), area, face);
    expect(clampInto(p.bounds, area)).toEqual(p.bounds);
    expect(anchorFrom(p.bounds, p.feet)).toEqual(anchor);
  });

  it('lets her face reach every edge while the window stays on screen', () => {
    const tall = buddyWindowSize(4).height;
    const corners = [
      { x: 0, y: 0 },
      { x: area.width, y: 0 },
      { x: 0, y: area.height },
      { x: area.width, y: area.height },
    ];
    for (const spot of corners) {
      const anchor = clampAnchor(spot, area, face);
      // Her face is flush with the edges it was pushed against.
      expect(Math.min(anchor.x - face / 2, area.width - anchor.x - face / 2)).toBe(0);
      expect(Math.min(anchor.y - face, area.height - anchor.y)).toBe(0);
      const p = placement(anchor, 4, tall, area, face);
      expect(clampInto(p.bounds, area)).toEqual(p.bounds);
      expect(anchorFrom(p.bounds, p.feet)).toEqual(anchor);
      expect(p.feet.x - face / 2).toBeGreaterThanOrEqual(0);
      expect(p.feet.x + face / 2).toBeLessThanOrEqual(p.bounds.width);
      expect(p.feet.y - face).toBeGreaterThanOrEqual(0);
      expect(p.feet.y).toBeLessThanOrEqual(p.bounds.height);
    }
  });

  it('keeps her feet in their usual spot away from the edges', () => {
    const p = placement({ x: 900, y: 700 }, 4, 0, area, face);
    expect(p.feet).toEqual({ x: p.bounds.width / 2, y: p.bounds.height - FOOT_ROOM });
  });

  it('is as tall as the room above her feet allows, up to most of the screen', () => {
    const usual = buddyWindowSize(4).height;
    expect(buddyHeight({ x: 1500, y: 1030 }, area, 4)).toBe(Math.floor(area.height * TALL_SHARE));
    expect(buddyHeight({ x: 1500, y: 500 }, area, 4)).toBe(500 + FOOT_ROOM);
    expect(buddyHeight({ x: 1500, y: 200 }, area, 4)).toBe(usual);
    const feet = { x: 1500, y: 1030 };
    const p = placement(feet, 4, buddyHeight(feet, area, 4), area, face);
    expect(p.bounds.y + p.feet.y).toBe(feet.y);
    expect(anchorFrom(p.bounds, p.feet)).toEqual(feet);
    expect(clampInto(p.bounds, area)).toEqual(p.bounds);
  });

  it('keeps a grown face on screen at an edge', () => {
    const small = faceSize(2, 1);
    const big = faceSize(8, 1);
    const anchor = clampAnchor({ x: area.width, y: area.height }, area, small);
    const grown = clampAnchor(anchor, area, big);
    expect(grown.x + big / 2).toBe(area.width);
    expect(grown.y).toBe(area.height);
  });

  it('pulls a window back inside the work area', () => {
    const size = windowSize(4);
    expect(clampInto({ x: -500, y: 2000, ...size }, area)).toEqual({
      x: 0,
      y: area.height - size.height,
      ...size,
    });
    const inside = { x: 100, y: 100, ...size };
    expect(clampInto(inside, area)).toEqual(inside);
  });

  it('reuses a saved spot only while a display shows it', () => {
    expect(usableAnchor({ x: 2500, y: 900 }, [area, second])).toEqual({ x: 2500, y: 900 });
    expect(usableAnchor({ x: 2500, y: 900 }, [area])).toBeNull();
    expect(usableAnchor(null, [area])).toBeNull();
    expect(usableAnchor({ x: 'a', y: 3 }, [area])).toBeNull();
    expect(usableAnchor({ x: Number.NaN, y: 3 }, [area])).toBeNull();
  });
});

describe('settings window', () => {
  const inside = (b: { x: number; y: number; width: number; height: number }, a: typeof area) =>
    b.x >= a.x && b.y >= a.y && b.x + b.width <= a.x + a.width && b.y + b.height <= a.y + a.height;

  it('first opens on her left, level with her message box', () => {
    const anchor = { x: 1500, y: 900 };
    const b = settingsBounds(null, anchor, face, [area], area);
    expect(b.x + b.width).toBeLessThanOrEqual(anchor.x - face / 2);
    expect(b.y + b.height).toBe(anchor.y + FOOT_ROOM);
    expect({ width: b.width, height: b.height }).toEqual(SETTINGS_PANEL);
  });

  it('opens on her right when her left has no room', () => {
    const anchor = clampAnchor({ x: 0, y: 900 }, area, face);
    const b = settingsBounds(null, anchor, face, [area], area);
    expect(b.x).toBeGreaterThanOrEqual(anchor.x + face / 2);
    expect(inside(b, area)).toBe(true);
  });

  it('goes back wherever it was put, on any display', () => {
    for (const spot of [
      { x: 40, y: 30 },
      { x: 1200, y: 400 },
      { x: 3000, y: 200 },
    ]) {
      const b = settingsBounds(spot, { x: 1500, y: 900 }, face, [area, second], area);
      expect({ x: b.x, y: b.y }).toEqual(spot);
    }
  });

  it('stays wholly on the display it was put on', () => {
    const b = settingsBounds({ x: 1900, y: 1000 }, { x: 500, y: 900 }, face, [area, second], area);
    expect(inside(b, area)).toBe(true);
    const far = settingsBounds(
      { x: 4400, y: 1300 },
      { x: 500, y: 900 },
      face,
      [area, second],
      area,
    );
    expect(inside(far, second)).toBe(true);
  });

  it('opens beside her again when its display has gone', () => {
    const anchor = { x: 1500, y: 900 };
    const b = settingsBounds({ x: 3000, y: 200 }, anchor, face, [area], area);
    expect(b).toEqual(settingsBounds(null, anchor, face, [area], area));
  });

  it('fits a short screen', () => {
    const short = { x: 0, y: 0, width: 1280, height: 400 };
    const b = settingsBounds(null, { x: 900, y: 390 }, face, [short], short);
    expect(b.height).toBe(400);
    expect(inside(b, short)).toBe(true);
  });
});

describe('size', () => {
  it('stays within the range', () => {
    expect(clampSpriteScale(2.4)).toBe(2.4);
    expect(clampSpriteScale(0)).toBe(MIN_SPRITE_SCALE);
    expect(clampSpriteScale(99)).toBe(MAX_SPRITE_SCALE);
    expect(clampSpriteScale(Number.NaN)).toBe(DEFAULT_SPRITE_SCALE);
  });

  it('draws whole screen pixels per sprite pixel at any display scaling', () => {
    expect(crispScale(4, 1)).toBe(4);
    expect(crispScale(3, 1.5) * 1.5).toBe(Math.round(3 * 1.5));
    expect(Number.isInteger(crispScale(2.25, 1.25) * 1.25)).toBe(true);
    expect(crispScale(1.5, 0)).toBe(2);
  });

  it('changes the visible size with every step', () => {
    for (const dpr of [1, 1.25, 1.5, 2]) {
      let s = MIN_SPRITE_SCALE;
      let drawn = crispScale(s, dpr);
      while (s < MAX_SPRITE_SCALE) {
        s = stepScale(s, 1, dpr);
        const next = crispScale(s, dpr);
        expect(next).toBeGreaterThan(drawn);
        drawn = next;
      }
      expect(stepScale(4, -1, dpr)).toBeLessThan(4);
      expect(stepScale(MIN_SPRITE_SCALE, -1, dpr)).toBe(MIN_SPRITE_SCALE);
    }
  });

  it('gives the face room in the window at every size', () => {
    for (let s = MIN_SPRITE_SCALE; s <= MAX_SPRITE_SCALE; s += 0.25) {
      const { width, height } = buddyWindowSize(s);
      const face = 32 * crispScale(s, 1.25);
      expect(width).toBeGreaterThanOrEqual(face + 120);
      // Face plus about nine lines of bubble and the message box, so a long reply cannot push her down.
      expect(height).toBeGreaterThanOrEqual(face + 240);
    }
  });
});

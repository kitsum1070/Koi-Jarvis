/**
 * Where the buddy window goes. Coordinates are screen positions in
 * device-independent pixels.
 *
 * The buddy is placed by her anchor: the point under the middle of her feet.
 * Growing or shrinking her changes the window around that point, so she stays
 * planted where she was put.
 *
 * Only her face has to stay on screen, so she can stand flush against any edge.
 * The window itself always stays inside the work area; near an edge it stops
 * short and her face moves inside it instead. The page gets her feet inside
 * the window (see placement) and arranges the bubble and message box around
 * her in the room that leaves (see layout.ts).
 *
 * The settings panel is a window of its own, so it can go anywhere on any
 * display while she stays put (see settingsBounds).
 */
import { buddyWindowSize, crispScale } from './types';

export interface Point {
  x: number;
  y: number;
}

export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** The settings window's size; a shorter screen gets a shorter window that scrolls. */
export const SETTINGS_PANEL = { width: 380, height: 560 };

/** Space between her face and the settings window when it opens beside her. */
const SETTINGS_GAP = 8;

/**
 * Room under her feet in her usual window, for the message box and the lyrics
 * strip in its place: a 6px gap, two 16px rows of lyrics in their 16px frame
 * (the 32px box fits in it) and the 8px bottom padding. At the bottom of a
 * screen that room would be off screen, so both move above her instead.
 */
export const FOOT_ROOM = 62;

/** Gap kept between the default spot and the bottom-right corner of the work area. */
const CORNER_GAP = { right: 16, bottom: 8 };

/** The buddy window reaches up to this share of the screen's height, so a long reply has room. */
export const TALL_SHARE = 0.7;

/** Her face as drawn on a display, in device-independent pixels; see crispScale. */
export function faceSize(scale: number, devicePixelRatio: number): number {
  return 32 * crispScale(scale, devicePixelRatio);
}

/**
 * How tall the buddy window is where she stands: as tall as the room above her
 * feet allows, up to TALL_SHARE of the screen, and never less than her usual
 * height. The extra height is clear and lets clicks through; it is there so a
 * long reply shows whole without the window having to resize (on Windows a
 * resize shows the old frame shifted for a moment, so her face would jump).
 */
export function buddyHeight(anchor: Point, area: Box, scale: number): number {
  const usual = buddyWindowSize(scale).height;
  const room = anchor.y + FOOT_ROOM - area.y;
  return Math.max(usual, Math.floor(Math.min(room, area.height * TALL_SHARE)));
}

/** `tall` is a height from buddyHeight; below her usual height it changes nothing. */
export function windowSize(scale: number, tall = 0): { width: number; height: number } {
  const usual = buddyWindowSize(scale);
  return { width: usual.width, height: Math.max(usual.height, tall) };
}

/** Her usual window around the anchor: centred on her, with FOOT_ROOM under her feet. */
export function boundsAt(anchor: Point, scale: number, tall = 0): Box {
  const size = windowSize(scale, tall);
  return {
    x: Math.round(anchor.x - size.width / 2),
    y: Math.round(anchor.y + FOOT_ROOM - size.height),
    ...size,
  };
}

export interface Placement {
  /** The window, wholly inside the work area. */
  bounds: Box;
  /** Her feet inside the buddy column, in CSS pixels from its top-left corner. */
  feet: Point;
}

/**
 * The window for an anchor, kept inside the work area, and where her feet land
 * inside it. Away from the edges the feet sit in their usual spot; near an
 * edge the window stops and the feet move towards it.
 */
export function placement(
  anchor: Point,
  scale: number,
  tall: number,
  area: Box,
  face: number,
): Placement {
  const bounds = clampInto(boundsAt(anchor, scale, tall), area);
  return {
    bounds,
    feet: {
      x: clampRange(anchor.x - bounds.x, face / 2, bounds.width - face / 2),
      y: clampRange(anchor.y - bounds.y, face, bounds.height),
    },
  };
}

/** The anchor back from a window and her feet in it, after the window was moved as a whole. */
export function anchorFrom(bounds: Box, feet: Point): Point {
  return {
    x: Math.round(bounds.x + feet.x),
    y: Math.round(bounds.y + feet.y),
  };
}

/** Moves an anchor the least it takes for her whole face to be inside an area. */
export function clampAnchor(anchor: Point, area: Box, face: number): Point {
  const fit = (v: number, min: number, max: number) =>
    Math.max(Math.ceil(min), Math.min(Math.round(v), Math.floor(max)));
  return {
    x: fit(anchor.x, area.x + face / 2, area.x + area.width - face / 2),
    y: fit(anchor.y, area.y + face, area.y + area.height),
  };
}

/** The default spot: bottom-right of a work area, just above the taskbar. */
export function cornerAnchor(area: Box, face: number): Point {
  return {
    x: Math.round(area.x + area.width - CORNER_GAP.right - face / 2),
    y: area.y + area.height - CORNER_GAP.bottom,
  };
}

/** Moves a box the least it takes to sit wholly inside an area (top-left wins if it is too big). */
export function clampInto(box: Box, area: Box): Box {
  const clamp = (v: number, min: number, max: number) =>
    Math.round(Math.max(min, Math.min(v, max)));
  return {
    ...box,
    x: clamp(box.x, area.x, area.x + area.width - box.width),
    y: clamp(box.y, area.y, area.y + area.height - box.height),
  };
}

export function containsPoint(area: Box, p: Point): boolean {
  return (
    p.x >= area.x && p.x <= area.x + area.width && p.y >= area.y && p.y <= area.y + area.height
  );
}

/** A saved anchor is worth reusing only while a display still shows that spot. */
export function usableAnchor(saved: unknown, areas: Box[]): Point | null {
  if (!saved || typeof saved !== 'object') return null;
  const { x, y } = saved as Partial<Point>;
  if (
    typeof x !== 'number' ||
    typeof y !== 'number' ||
    !Number.isFinite(x) ||
    !Number.isFinite(y)
  ) {
    return null;
  }
  return areas.some((a) => containsPoint(a, { x, y })) ? { x, y } : null;
}

/**
 * Where the settings window goes. It opens where it was last put while a display
 * still shows that spot, pulled wholly onto that display. Otherwise it opens
 * beside her, on her left when it fits there and on her right if not, with its
 * bottom level with the bottom of her message box.
 */
export function settingsBounds(
  saved: Point | null,
  anchor: Point,
  face: number,
  areas: Box[],
  near: Box,
): Box {
  const sizeIn = (area: Box) => ({
    width: Math.min(SETTINGS_PANEL.width, area.width),
    height: Math.min(SETTINGS_PANEL.height, area.height),
  });
  const spot = usableAnchor(saved, areas);
  if (spot) {
    const area = areas.find((a) => containsPoint(a, spot)) ?? near;
    return clampInto({ ...spot, ...sizeIn(area) }, area);
  }
  const size = sizeIn(near);
  const left = anchor.x - face / 2 - SETTINGS_GAP - size.width;
  const right = anchor.x + face / 2 + SETTINGS_GAP;
  const fitsLeft = left >= near.x;
  const fitsRight = right + size.width <= near.x + near.width;
  return clampInto(
    {
      x: fitsLeft || !fitsRight ? left : right,
      y: anchor.y + FOOT_ROOM - size.height,
      ...size,
    },
    near,
  );
}

export function sameBox(a: Box, b: Box): boolean {
  return a.x === b.x && a.y === b.y && a.width === b.width && a.height === b.height;
}

/** `v` limited to [min, max]; min wins when the range is empty. */
function clampRange(v: number, min: number, max: number): number {
  return Math.max(min, Math.min(v, max));
}

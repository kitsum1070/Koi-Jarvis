import { describe, expect, it } from 'vitest';
import {
  buddyLayout,
  GAP,
  INPUT_HEIGHT,
  MOUTH_Y,
  PAD,
  type BuddyLayout,
  type LayoutInput,
} from './layout';
import { FOOT_ROOM } from './placement';
import { buddyWindowSize } from './types';

const usual = buddyWindowSize(4);
const view = { width: usual.width, height: 700 };
const face = 128;
const base: LayoutInput = { view, feet: null, face, bubbleWidth: 200, dpr: 1 };

function inside(box: { left: number; top: number; width: number; height: number }) {
  expect(box.left).toBeGreaterThanOrEqual(0);
  expect(box.top).toBeGreaterThanOrEqual(0);
  expect(box.left + box.width).toBeLessThanOrEqual(view.width);
  expect(box.top + box.height).toBeLessThanOrEqual(view.height);
}

const mouthOf = (at: BuddyLayout, f = face) => Math.round(at.face.top + f * MOUTH_Y);

/** The bubble's border box, from its anchored edges, for a drawn size. */
function bubbleBox(at: BuddyLayout, width: number, height: number) {
  const b = at.bubble;
  const left = b.left ?? view.width - (b.right ?? 0) - width;
  const top = b.top ?? view.height - (b.bottom ?? 0) - height;
  return { left, top, width, height };
}

/** Where the tail's middle is, in column pixels, for a bubble beside her. */
function tailMiddle(at: BuddyLayout) {
  const b = at.bubble;
  return b.grow === 'up' ? view.height - (b.bottom ?? 0) - b.tail : (b.top ?? 0) + b.tail;
}

describe('buddy layout', () => {
  it('speaks from her mouth in her usual spot, with the box under her', () => {
    const at = buddyLayout(base);
    expect(at.face).toEqual({ left: (view.width - face) / 2, top: view.height - FOOT_ROOM - face });
    expect(at.input.top).toBe(at.face.top + face + GAP);
    // The room under her takes two rows of lyrics, so the 32px box has 16px to spare.
    expect(at.input.top + INPUT_HEIGHT + 16 + PAD.bottom).toBe(view.height);
    expect(at.caption).toBeNull();
    expect(at.bubble.side).toBe('left');
    expect(at.bubble.grow).toBe('up');
    // Its right edge stops just short of her face, and the 6px tail reaches her cheek.
    const edge = view.width - (at.bubble.right ?? 0);
    expect(edge).toBe(at.face.left);
    expect(tailMiddle(at)).toBe(mouthOf(at));
    // In the middle of the column it has the room on her left; by an edge, up to 300px.
    expect(at.bubble.maxWidth).toBe(at.face.left - PAD.side);
    const byEdge = buddyLayout({ ...base, feet: { x: view.width - face / 2, y: 600 } });
    expect(byEdge.bubble.maxWidth).toBe(300);
  });

  it('sizes the box with her face, within the column', () => {
    const width = (f: number) => buddyLayout({ ...base, face: f }).input.width;
    expect(width(128)).toBe(196);
    expect(width(256)).toBe(384);
    expect(width(48)).toBe(196);
    expect(width(96)).toBeLessThan(width(160));
  });

  it('keeps the box clear of the bubble where the column allows', () => {
    const at = buddyLayout({ ...base, bubbleHeight: 400 });
    const bubble = bubbleBox(at, 200, 400);
    expect(at.input.left).toBeGreaterThanOrEqual(bubble.left + bubble.width + GAP);
    // The box is under her, so nothing moves, and the bubble can grow up to the top.
    expect(at.input.top).toBe(at.face.top + face + GAP);
    expect(at.bubble.maxHeight).toBe(view.height - (at.bubble.bottom ?? 0) - PAD.top);
  });

  it('at the bottom-right corner, moves the box over her above a tall bubble', () => {
    const corner = { ...base, feet: { x: view.width - face / 2, y: view.height } };
    const short = buddyLayout({ ...corner, bubbleHeight: 51 });
    expect(short.face.top + face).toBe(view.height);
    expect(short.bubble.side).toBe('left');
    expect(short.input.top + INPUT_HEIGHT + GAP).toBe(short.face.top);
    inside(short.input);
    expect(short.input.left + short.input.width).toBe(view.width - PAD.side);

    const tall = buddyLayout({ ...corner, bubbleHeight: 300 });
    const bubble = bubbleBox(tall, 200, 300);
    expect(tall.input.top + INPUT_HEIGHT + GAP).toBe(bubble.top);
    inside(tall.input);
    expect(tailMiddle(tall)).toBe(mouthOf(tall));
    // However tall the reply, it leaves room for the box above it, and scrolls instead.
    const huge = buddyLayout({ ...corner, bubbleHeight: 5000 });
    expect(huge.input.top).toBe(PAD.top);
    expect(huge.bubble.maxHeight).toBe(
      view.height - (huge.bubble.bottom ?? 0) - PAD.top - INPUT_HEIGHT - GAP,
    );
  });

  it('speaks to her right at the left edge of the screen', () => {
    const at = buddyLayout({ ...base, feet: { x: face / 2, y: 600 } });
    expect(at.face.left).toBe(0);
    expect(at.bubble.side).toBe('right');
    expect(at.bubble.left).toBe(face + 6);
    expect(tailMiddle(at)).toBe(mouthOf(at));
  });

  it('grows the bubble down from her mouth at the top of the screen', () => {
    // A small face at the top leaves under 96px over her mouth, so the bubble hangs from it.
    const small = 64;
    const at = buddyLayout({ ...base, face: small, feet: { x: view.width / 2, y: small } });
    expect(at.face.top).toBe(0);
    expect(at.bubble.side).toBe('left');
    expect(at.bubble.grow).toBe('down');
    expect(tailMiddle(at)).toBe(mouthOf(at, small));
    // The box under her starts past the bubble's edge, so the bubble may run to the bottom.
    expect(at.bubble.maxHeight).toBe(view.height - PAD.bottom - (at.bubble.top ?? 0));
  });

  it('hangs a reply too long for the room over her mouth from it instead', () => {
    const small = 64;
    const nearTop = { ...base, face: small, feet: { x: view.width / 2, y: 40 + small } };
    expect(buddyLayout({ ...nearTop, bubbleHeight: 60 }).bubble.grow).toBe('up');
    const long = buddyLayout({ ...nearTop, bubbleHeight: 200 });
    expect(long.bubble.grow).toBe('down');
    expect(tailMiddle(long)).toBe(mouthOf(long, small));
    // Held to the room below, it still measures more than the room above, so it stays down.
    const held = buddyLayout({ ...nearTop, bubbleHeight: long.bubble.maxHeight });
    expect(held.bubble.grow).toBe('down');
  });

  it('never covers her face', () => {
    const spots = [
      null,
      { x: 0, y: 0 },
      { x: 9999, y: 9999 },
      { x: 50, y: 400 },
      { x: 250, y: 200 },
    ];
    for (const feet of spots) {
      for (const bubbleHeight of [0, 60, 300]) {
        const at = buddyLayout({ ...base, feet, bubbleHeight });
        const faceBox = { ...at.face, width: face, height: face };
        inside(faceBox);
        inside(at.input);
        const boxOverlaps = !(
          at.input.top >= at.face.top + face || at.input.top + at.input.height <= at.face.top
        );
        expect(boxOverlaps).toBe(false);
        const height = Math.min(bubbleHeight || 60, at.bubble.maxHeight);
        const bubble = bubbleBox(at, Math.min(200, at.bubble.maxWidth), height);
        const bubbleOverlaps =
          bubble.left < at.face.left + face &&
          bubble.left + bubble.width > at.face.left &&
          bubble.top < at.face.top + face &&
          bubble.top + bubble.height > at.face.top;
        expect(bubbleOverlaps).toBe(false);
        expect(at.bubble.maxHeight).toBeGreaterThan(0);
      }
    }
  });

  it('gives a long message a wider box and moves the taller box over her', () => {
    const tall = INPUT_HEIGHT + 3 * 16;
    const at = buddyLayout({ ...base, inputWide: true, inputHeight: tall });
    expect(at.input.width).toBe(320);
    expect(at.input.height).toBe(tall);
    // No room for it under her, so it sits over her face.
    expect(at.input.top + tall + GAP).toBe(at.face.top);
    inside(at.input);
  });

  it('puts a box too tall for both sides on the roomier side, no taller than that room', () => {
    // Near the top of the screen: 48px over her, far more under her.
    const nearTop = buddyLayout({
      ...base,
      feet: { x: view.width / 2, y: face + 60 },
      inputHeight: 900,
    });
    expect(nearTop.input.top).toBe(nearTop.face.top + face + GAP);
    expect(nearTop.input.top + nearTop.input.height).toBe(view.height - PAD.bottom + 1);
    // At the bottom of the screen there is no room under her, so it fills the room over her.
    const atBottom = buddyLayout({
      ...base,
      feet: { x: view.width / 2, y: view.height },
      inputHeight: 900,
    });
    expect(atBottom.input.top).toBe(PAD.top);
    expect(atBottom.input.top + atBottom.input.height + GAP).toBe(atBottom.face.top);
  });

  it('in a column too narrow to speak beside her, points the tail down at her', () => {
    const narrow = { ...base, view: { width: 300, height: 700 } };
    const at = buddyLayout({ ...narrow, bubbleWidth: 280, feet: { x: 300 - 70, y: 600 } });
    expect(at.bubble.side).toBe('above');
    const tailX = (at.bubble.left ?? 0) + 8 + at.bubble.tail;
    expect(Math.abs(tailX - (at.face.left + face / 2))).toBeLessThanOrEqual(1);
  });

  it('lands her face on whole screen pixels', () => {
    const at = buddyLayout({ ...base, face: 102.4, feet: { x: 151, y: 501 }, dpr: 1.25 });
    expect(Number.isInteger(at.face.left * 1.25)).toBe(true);
    expect(Number.isInteger(Math.round(at.face.top * 1.25 * 1000) / 1000)).toBe(true);
  });
});

describe('lyrics strip slot', () => {
  const one = { width: 200, height: 32 };
  const two = { width: 360, height: 48 };

  const overlap = (
    a: { left: number; top: number; width: number; height: number },
    b: { left: number; top: number; width: number; height: number },
  ) =>
    a.left < b.left + b.width &&
    a.left + a.width > b.left &&
    a.top < b.top + b.height &&
    a.top + a.height > b.top;

  it('sits above her head, centred, clear of the box under her in her usual spot', () => {
    const at = buddyLayout({ ...base, caption: two });
    const strip = at.caption!;
    expect(strip.below).toBe(false);
    expect(strip.shared).toBe(false);
    expect(strip.top + strip.height + GAP).toBe(at.face.top);
    expect(strip.left + strip.width / 2).toBe(at.face.left + face / 2);
    expect(at.input.top).toBe(at.face.top + face + GAP);
  });

  it('goes under her when the box is above her at the bottom of the screen', () => {
    const at = buddyLayout({ ...base, caption: one, feet: { x: 300, y: view.height - 50 } });
    if (at.input.top < at.face.top) {
      expect(at.caption!.below).toBe(true);
      expect(at.caption!.shared).toBe(false);
    }
  });

  it('shares the box slot, and makes way for it, only where the other side has no room', () => {
    for (const caption of [one, two]) {
      const low = buddyLayout({
        ...base,
        caption,
        feet: { x: view.width - face / 2, y: view.height - 8 },
      }).caption!;
      expect(low.below).toBe(false);
      expect(low.shared).toBe(true);
      inside(low);
      const high = buddyLayout({ ...base, caption, feet: { x: 300, y: face } }).caption!;
      expect(high.below).toBe(true);
      expect(high.shared).toBe(true);
      inside(high);
    }
  });

  it('keeps out of the way of a long draft that moves the box over her', () => {
    const at = buddyLayout({ ...base, caption: one, inputHeight: 200, inputWide: true });
    const strip = at.caption!;
    expect(strip.below).toBe(false);
    if (at.input.top < at.face.top) expect(strip.shared).toBe(true);
  });

  it('stays inside the column by an edge, off centre', () => {
    const left = buddyLayout({ ...base, caption: two, feet: { x: face / 2, y: 600 } }).caption!;
    expect(left.left).toBe(PAD.side);
    const right = buddyLayout({ ...base, caption: two, feet: { x: view.width, y: 600 } }).caption!;
    expect(right.left + right.width).toBe(view.width - PAD.side);
  });

  it('never covers her face or the bubble, and keeps its side for the song', () => {
    const xs = [0, face / 2, 140, view.width / 2, view.width - 140, view.width];
    const ys = [
      face,
      face + 40,
      300,
      view.height - 120,
      view.height - FOOT_ROOM,
      view.height - 30,
      view.height,
    ];
    for (const f of [48, 96, 128, 192, 256]) {
      for (const x of xs) {
        for (const y of ys) {
          for (const caption of [one, two]) {
            const sides = new Set<boolean>();
            for (const bubbleHeight of [0, 40, 120, 300, 2000]) {
              for (const inputHeight of [INPUT_HEIGHT, INPUT_HEIGHT + 64]) {
                const input = {
                  ...base,
                  face: f,
                  feet: { x, y },
                  caption,
                  bubbleHeight,
                  inputHeight,
                };
                const at = buddyLayout(input);
                const strip = at.caption!;
                sides.add(strip.below);
                inside(strip);
                expect(overlap(strip, { ...at.face, width: f, height: f })).toBe(false);
                if (bubbleHeight > 0) {
                  const height = Math.min(bubbleHeight, at.bubble.maxHeight);
                  const bubble = bubbleBox(at, Math.min(200, at.bubble.maxWidth), height);
                  if (overlap(strip, bubble)) {
                    throw new Error(
                      `strip under the bubble: ${JSON.stringify({ f, x, y, caption, bubbleHeight, strip, bubble })}`,
                    );
                  }
                }
              }
            }
            // Under or above is decided by the song and her spot, never by a reply or a draft.
            expect(sides.size).toBe(1);
          }
        }
      }
    }
  });

  it('leaves the bubble where it was, giving up only the strip height of its room', () => {
    const without = buddyLayout({ ...base, bubbleHeight: 120 });
    const withStrip = buddyLayout({ ...base, bubbleHeight: 120, caption: two });
    const { maxHeight, ...place } = withStrip.bubble;
    const { maxHeight: before, ...was } = without.bubble;
    expect(place).toEqual(was);
    expect(maxHeight).toBeGreaterThanOrEqual(before - two.height - GAP);
  });
});

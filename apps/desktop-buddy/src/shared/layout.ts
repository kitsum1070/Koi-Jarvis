/**
 * Where her face, message box and speech bubble go inside the buddy column.
 * Coordinates are CSS pixels from the column's top-left corner.
 *
 * Her face sits where the main process put her feet (see placement.ts). The
 * box goes below her, or above her at the bottom of a screen or when a long
 * message needs more lines than fit under her.
 *
 * The bubble speaks from her mouth: it sits beside her face, on her left when
 * there is room there and on her right otherwise, with its tail pointing at her
 * mouth. It grows upwards from her mouth, or downwards near the top of a screen.
 * Where it would run into the box, the box moves out of its way. Only a column
 * too narrow for a bubble beside her puts it over or under her instead.
 * Nothing ever covers her face.
 *
 * The lyrics strip is centred on her, on the side of her face the box does not
 * use (above her head in her usual spot), so it stays in view while the box
 * shows. Only where that side has no room does it share the box's slot and
 * make way for the box. Its size is fixed for a whole song (from the song's
 * longest line), so it never jumps between lines, and it keeps clear of the
 * bubble the same way the box does.
 */
import { FOOT_ROOM, type Point } from './placement';

/** Matches the .buddy padding in styles.css. */
export const PAD = { top: 6, side: 8, bottom: 8 };
/** Space between her face, the box and the bubble; the bubble's tail fills its gap. */
export const GAP = 6;
/** The message box's height, set on the element so FOOT_ROOM always fits it. */
export const INPUT_HEIGHT = 32;
/** The box is this many times as wide as her face, so it grows and shrinks with her... */
const INPUT_PER_FACE = 1.5;
/** ...but stays wide enough for its 18-character placeholder and the gear. */
const MIN_INPUT_WIDTH = 196;
/** A long message widens the box to this, or the column if that is narrower. */
const WIDE_INPUT_WIDTH = 320;
/** The bubble stays above her while at least this much room is left there. */
const MIN_BUBBLE_ROOM = 96;
/** The bubble's border, and half its tail, so the tail stays off the rounded corners. */
const BUBBLE_BORDER = 8;
const TAIL_HALF = 7;
/** How far the tail reaches past the bubble's edge (see .bubble-tail in styles.css). */
const TAIL_OUT = 6;
/** Beside her, the tail's middle sits this far from the bubble's bottom (or top) edge. */
const TAIL_FROM_EDGE = BUBBLE_BORDER + TAIL_HALF + 4;
/** Her mouth, as a share of her face's height from its top (row 24 of 32 in every sprite). */
export const MOUTH_Y = 0.76;
/**
 * On her left the hair starts an eighth of the face in from the sprite's edge at mouth height,
 * so the tail's tip may reach this far in (at most TAIL_OUT, so the bubble itself stays off her).
 */
const LEFT_HAIR = 0.1;
/** A bubble beside her needs at least this much width, and never gets wider than the most. */
const MIN_SIDE_BUBBLE = 160;
const MAX_BUBBLE_WIDTH = 300;

export interface LayoutInput {
  /** The buddy column's size. */
  view: { width: number; height: number };
  /** Her feet in the column; null puts them in their usual spot. */
  feet: Point | null;
  /** Her face's drawn size. */
  face: number;
  /** The bubble's width as drawn; 0 before it has been measured. */
  bubbleWidth: number;
  /** The bubble's height as drawn; 0 while no reply is showing. */
  bubbleHeight?: number;
  /** Screen pixels per CSS pixel, so her face lands on whole screen pixels and stays crisp. */
  dpr: number;
  /** The height the message box needs for its text; a long message wraps onto more lines. */
  inputHeight?: number;
  /** A long message gets a wider box, so more of it shows on each line. */
  inputWide?: boolean;
  /** The room lyrics drawn beside her keep (see herSlotSize); null with none there. */
  caption?: { width: number; height: number } | null;
}

export type BubbleSide = 'left' | 'right' | 'above' | 'below';

export interface BubblePlace {
  /** Beside her face (left, right), or over or under her when the column is too narrow. */
  side: BubbleSide;
  /** Beside her: whether it grows up from her mouth (anchored by `bottom`) or down (by `top`). */
  grow: 'up' | 'down';
  /** CSS offsets in the column: one of left/right and one of top/bottom is set. */
  left?: number;
  right?: number;
  top?: number;
  bottom?: number;
  maxWidth: number;
  maxHeight: number;
  /**
   * Beside her: the tail's middle, from the bubble's anchored outer edge (bottom when it
   * grows up, top when it grows down). Over or under her: where the tail points, from the
   * left of the bubble's padding box.
   */
  tail: number;
}

export interface BuddyLayout {
  face: { left: number; top: number };
  input: { left: number; top: number; width: number; height: number };
  bubble: BubblePlace;
  /** The lyrics strip's slot; `below` says whether it is under her, `shared` whether the box
   *  can show over it (it then makes way while the box shows). */
  caption: {
    left: number;
    top: number;
    width: number;
    height: number;
    below: boolean;
    shared: boolean;
  } | null;
}

/** The box or the strip: something in the slot under (or over) her that the bubble keeps clear of. */
interface SlotItem {
  left: number;
  top: number;
  width: number;
  height: number;
  below: boolean;
}

const clamp = (v: number, min: number, max: number) => Math.max(min, Math.min(v, max));

export function buddyLayout({
  view,
  feet,
  face,
  bubbleWidth,
  bubbleHeight = 0,
  dpr,
  inputHeight = INPUT_HEIGHT,
  inputWide = false,
  caption = null,
}: LayoutInput): BuddyLayout {
  const ratio = dpr > 0 ? dpr : 1;
  const snap = (v: number) => Math.round(v * ratio) / ratio;
  const at = feet ?? { x: view.width / 2, y: view.height - FOOT_ROOM };

  const faceLeft = snap(clamp(at.x - face / 2, 0, view.width - face));
  const faceTop = snap(clamp(at.y - face, 0, view.height - face));
  const faceRight = faceLeft + face;
  const faceMid = faceLeft + face / 2;
  const faceBottom = faceTop + face;
  const mouth = Math.round(faceTop + face * MOUTH_Y);

  // Which side of her face the bubble speaks from: her left if it fits there, else her right.
  const room = view.width - 2 * PAD.side;
  const leftTip = Math.round(faceLeft + Math.min(face * LEFT_HAIR, TAIL_OUT));
  const rightTip = Math.round(faceRight);
  const leftEdge = leftTip - TAIL_OUT; // the bubble's right edge when it is on her left
  const rightEdge = rightTip + TAIL_OUT; // the bubble's left edge when it is on her right
  const roomLeft = leftEdge - PAD.side;
  const roomRight = view.width - PAD.side - rightEdge;
  const beside: 'left' | 'right' | null =
    roomLeft >= MIN_SIDE_BUBBLE ? 'left' : roomRight >= MIN_SIDE_BUBBLE ? 'right' : null;
  const sideWidth = Math.min(MAX_BUBBLE_WIDTH, beside === 'left' ? roomLeft : roomRight);
  const bubbleWide = Math.min(bubbleWidth > 0 ? bubbleWidth : sideWidth, sideWidth);
  const bubbleSpan =
    beside === 'left'
      ? { from: leftEdge - bubbleWide, to: leftEdge }
      : { from: rightEdge, to: rightEdge + bubbleWide };

  // The message box: under her where there is room (1px slack for the snapping), else over her.
  // A long message makes it taller than the room under her, so it moves over her and grows
  // upwards. When neither side has room for all of it, it takes the roomier side, never grows
  // past the room there, and scrolls instead. With the bubble beside her, the box starts at her
  // face's edge on the bubble's side where the column allows, so the two keep clear.
  const inputWidth = inputWide
    ? Math.min(WIDE_INPUT_WIDTH, room)
    : Math.round(clamp(face * INPUT_PER_FACE, Math.min(MIN_INPUT_WIDTH, room), room));
  const centred = faceMid - inputWidth / 2;
  const clearOfBubble =
    beside === 'left'
      ? Math.max(centred, leftEdge + GAP)
      : beside === 'right'
        ? Math.min(centred, rightEdge - GAP - inputWidth)
        : centred;
  const inputLeft = snap(clamp(clearOfBubble, PAD.side, view.width - PAD.side - inputWidth));
  const wanted = Math.max(INPUT_HEIGHT, inputHeight);
  const roomUnder = view.height - PAD.bottom - (faceBottom + GAP);
  const roomOver = faceTop - GAP - PAD.top;
  const inputBelow = wanted <= roomUnder + 1 || (wanted > roomOver && roomUnder > roomOver);
  const boxHeight = Math.max(
    INPUT_HEIGHT,
    Math.min(wanted, Math.floor(inputBelow ? roomUnder + 1 : roomOver)),
  );
  const box: SlotItem = {
    left: inputLeft,
    top: snap(inputBelow ? faceBottom + GAP : faceTop - GAP - boxHeight),
    width: inputWidth,
    height: boxHeight,
    below: inputBelow,
  };

  // The lyrics strip: centred on her and kept inside the column, on the side the one-line box
  // does not use when it fits there, so a reply or a draft never decides its side.
  let strip: SlotItem | null = null;
  if (caption && caption.width > 0 && caption.height > 0) {
    const width = Math.min(Math.round(caption.width), room);
    const height = Math.round(caption.height);
    const boxUsuallyBelow =
      INPUT_HEIGHT <= roomUnder + 1 || (INPUT_HEIGHT > roomOver && roomUnder > roomOver);
    const otherSideFits = boxUsuallyBelow ? height <= roomOver + 1 : height <= roomUnder + 1;
    const below = otherSideFits
      ? !boxUsuallyBelow
      : height <= roomUnder + 1 || (height > roomOver && roomUnder > roomOver);
    strip = {
      left: snap(clamp(faceMid - width / 2, PAD.side, view.width - PAD.side - width)),
      top: snap(below ? faceBottom + GAP : faceTop - GAP - height),
      width,
      height,
      below,
    };
  }
  const items = strip ? [box, strip] : [box];
  const result = (bubble: BubblePlace): BuddyLayout => ({
    face: { left: faceLeft, top: faceTop },
    input: { left: box.left, top: box.top, width: box.width, height: box.height },
    bubble,
    caption: strip && {
      ...strip,
      shared:
        strip.below === box.below &&
        strip.left < box.left + box.width &&
        strip.left + strip.width > box.left,
    },
  });

  if (beside) {
    const hits = items.filter((i) => i.left < bubbleSpan.to && i.left + i.width > bubbleSpan.from);
    const under = hits.filter((i) => i.below);
    const over = hits.filter((i) => !i.below);
    const reserve = (list: SlotItem[]) => Math.max(0, ...list.map((i) => i.height + GAP));
    // Grows up from her mouth; a box or strip over her that it would reach moves up above it.
    let upBottom = mouth + TAIL_FROM_EDGE;
    for (const i of under) upBottom = Math.min(upBottom, i.top - GAP);
    const roomUp = upBottom - PAD.top - reserve(over);
    // Or grows down from it; a box or strip under her that it would reach moves down below it.
    let downTop = mouth - TAIL_FROM_EDGE;
    for (const i of over) downTop = Math.max(downTop, i.top + i.height + GAP);
    const roomDown = view.height - PAD.bottom - downTop - reserve(under);
    // Up while that has the room, or the reply fits there; a reply that would have to
    // scroll above her mouth hangs from it instead when there is more room below.
    // (A bubble held to its room measures that height, hence the 1px slack.)
    const fitsUp = bubbleHeight < roomUp - 1;
    const up = roomUp >= roomDown || (roomUp >= MIN_BUBBLE_ROOM && (bubbleHeight === 0 || fitsUp));
    const maxHeight = Math.max(0, up ? roomUp : roomDown);
    const height = Math.min(bubbleHeight, maxHeight);
    if (height > 0) {
      if (up)
        for (const i of over) i.top = snap(Math.min(i.top, upBottom - height - GAP - i.height));
      else for (const i of under) i.top = snap(Math.max(i.top, downTop + height + GAP));
    }
    const anchored = up ? upBottom : downTop;
    const tailRoom = TAIL_HALF + BUBBLE_BORDER;
    const tail = Math.round(Math.max(tailRoom, up ? anchored - mouth : mouth - anchored));
    return result({
      side: beside,
      grow: up ? 'up' : 'down',
      ...(beside === 'left' ? { right: view.width - leftEdge } : { left: rightEdge }),
      ...(up ? { bottom: view.height - upBottom } : { top: downTop }),
      maxWidth: sideWidth,
      maxHeight,
      tail,
    });
  }

  // A column too narrow for a bubble beside her: above her, the box and the strip unless the
  // top of the screen leaves too little room, with the tail pointing down (or up) at her.
  const stackTop = Math.min(faceTop, ...items.filter((i) => !i.below).map((i) => i.top));
  const stackBottom = Math.max(
    faceBottom,
    ...items.filter((i) => i.below).map((i) => i.top + i.height),
  );
  const roomAbove = stackTop - GAP - PAD.top;
  const roomBelow = view.height - PAD.bottom - (stackBottom + GAP);
  const above = roomAbove >= MIN_BUBBLE_ROOM || roomAbove >= roomBelow;
  const maxWidth = room;
  const width = Math.min(bubbleWidth > 0 ? bubbleWidth : maxWidth, maxWidth);
  const bubbleLeft = snap(clamp(faceMid - width / 2, PAD.side, view.width - PAD.side - width));
  const inner = width - 2 * BUBBLE_BORDER;

  return result({
    side: above ? 'above' : 'below',
    grow: above ? 'up' : 'down',
    left: bubbleLeft,
    ...(above ? { bottom: view.height - (stackTop - GAP) } : { top: stackBottom + GAP }),
    maxWidth,
    maxHeight: Math.max(0, above ? roomAbove : roomBelow),
    tail: Math.round(
      clamp(
        faceMid - bubbleLeft - BUBBLE_BORDER,
        TAIL_HALF,
        Math.max(TAIL_HALF, inner - TAIL_HALF),
      ),
    ),
  });
}

export interface Span {
  top: number;
  bottom: number;
}

/**
 * Where the card for a double-clicked word goes, as a top offset in the column.
 * It floats over the bubble instead of growing it, so the reply never moves
 * while it is being read. It covers the lines above the word, which have been
 * read already, and goes under the word only when there is no room above.
 */
export function lookupCardTop(word: Span, cardHeight: number, viewHeight: number): number {
  const above = word.top - GAP - cardHeight;
  if (above >= PAD.top) return Math.round(above);
  const below = word.bottom + GAP;
  return Math.round(Math.max(PAD.top, Math.min(below, viewHeight - PAD.bottom - cardHeight)));
}

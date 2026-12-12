import { describe, expect, it } from 'vitest';
import { GAP, lookupCardTop, PAD } from './layout';

describe('lookupCardTop', () => {
  it('sits above the word, over the lines already read', () => {
    expect(lookupCardTop({ top: 400, bottom: 416 }, 120, 700)).toBe(400 - GAP - 120);
  });

  it('goes under the word when there is no room above', () => {
    expect(lookupCardTop({ top: 60, bottom: 76 }, 120, 700)).toBe(76 + GAP);
  });

  it('stays inside the column', () => {
    expect(lookupCardTop({ top: 40, bottom: 56 }, 300, 320)).toBe(320 - PAD.bottom - 300);
    expect(lookupCardTop({ top: 20, bottom: 36 }, 400, 300)).toBe(PAD.top);
  });
});

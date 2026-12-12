import { describe, expect, it } from 'vitest';
import { arrowStepIndex, listStepIndex } from './keyboard-nav';

describe('listStepIndex (J and K)', () => {
  it('moves one item and stops at either end', () => {
    expect(listStepIndex(5, 2, 1, 0)).toBe(3);
    expect(listStepIndex(5, 2, -1, 0)).toBe(1);
    expect(listStepIndex(5, 4, 1, 0)).toBe(4);
    expect(listStepIndex(5, 0, -1, 0)).toBe(0);
  });

  it('starts at the first item on screen when no item has the keyboard', () => {
    expect(listStepIndex(30, -1, 1, 12)).toBe(12);
    expect(listStepIndex(30, -1, -1, 12)).toBe(12);
    expect(listStepIndex(30, -1, 1, -1)).toBe(0);
  });

  it('has nowhere to go in an empty list', () => {
    expect(listStepIndex(0, -1, 1, -1)).toBe(-1);
  });
});

describe('arrowStepIndex', () => {
  it('stops at the ends of a vertical list', () => {
    expect(arrowStepIndex('ArrowDown', 0, 3, 'vertical')).toBe(1);
    expect(arrowStepIndex('ArrowDown', 2, 3, 'vertical')).toBe(2);
    expect(arrowStepIndex('ArrowUp', 0, 3, 'vertical')).toBe(0);
    expect(arrowStepIndex('Home', 2, 3, 'vertical')).toBe(0);
    expect(arrowStepIndex('End', 0, 3, 'vertical')).toBe(2);
  });

  it('wraps around a row of tabs', () => {
    expect(arrowStepIndex('ArrowRight', 2, 3, 'horizontal')).toBe(0);
    expect(arrowStepIndex('ArrowLeft', 0, 3, 'horizontal')).toBe(2);
    expect(arrowStepIndex('ArrowRight', 0, 3, 'horizontal')).toBe(1);
  });

  it('ignores keys for the other direction and other keys', () => {
    expect(arrowStepIndex('ArrowRight', 0, 3, 'vertical')).toBeNull();
    expect(arrowStepIndex('ArrowDown', 0, 3, 'horizontal')).toBeNull();
    expect(arrowStepIndex('Enter', 0, 3, 'vertical')).toBeNull();
    expect(arrowStepIndex('ArrowDown', 0, 0, 'vertical')).toBeNull();
  });
});

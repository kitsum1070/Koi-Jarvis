import { describe, expect, it } from 'vitest';
import { wordToLookUp } from './translate';

describe('wordToLookUp', () => {
  it('takes a double-clicked word or short phrase', () => {
    expect(wordToLookUp('  ambiguous ')).toBe('ambiguous');
    expect(wordToLookUp('look\nup')).toBe('look up');
    expect(wordToLookUp('模糊')).toBe('模糊');
  });

  it('skips punctuation, numbers and long selections', () => {
    expect(wordToLookUp('')).toBeNull();
    expect(wordToLookUp('42.')).toBeNull();
    expect(wordToLookUp('word '.repeat(30))).toBeNull();
  });
});

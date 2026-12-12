import { describe, expect, it } from 'vitest';
import { tokens, tokenStarts } from './LyricsDisplay';

describe('tokens', () => {
  it('splits words, keeping each space with its word', () => {
    expect(tokens('Paper lanterns drift')).toEqual(['Paper ', 'lanterns ', 'drift']);
  });

  it('gives each CJK character its own share', () => {
    expect(tokens('天空好想 rain')).toEqual(['天', '空', '好', '想', ' ', 'rain']);
    expect(tokens('夜に駆ける')).toEqual(['夜', 'に', '駆', 'け', 'る']);
  });

  it('loses no text', () => {
    for (const line of ['  two  spaces ', 'mixed 中文 and English', '「引用」、です。']) {
      expect(tokens(line).join('')).toBe(line);
    }
  });
});

describe('tokenStarts', () => {
  it('starts at the beginning, rises, and leaves the last tenth for holding the note', () => {
    const starts = tokenStarts(tokens('one two three four'));
    expect(starts[0]).toBe(0);
    for (let i = 1; i < starts.length; i++) expect(starts[i]!).toBeGreaterThan(starts[i - 1]!);
    expect(starts.at(-1)!).toBeLessThan(0.9);
  });

  it('gives longer words more time', () => {
    const long = tokenStarts(['a ', 'b ', 'extraordinary ', 'd']);
    const short = tokenStarts(['a ', 'b ', 'c ', 'd']);
    expect(long[3]! - long[2]!).toBeGreaterThan(short[3]! - short[2]!);
  });

  it('copes with an empty line', () => {
    expect(tokenStarts([])).toEqual([]);
  });
});

import { describe, expect, it } from 'vitest';
import { daypart } from './daypart';

const at = (hour: number, minute = 0) => new Date(2026, 0, 1, hour, minute);

describe('daypart', () => {
  it('maps each hour to its part of the day', () => {
    expect(daypart(at(6))).toBe('morning');
    expect(daypart(at(10, 59))).toBe('morning');
    expect(daypart(at(11))).toBe('day');
    expect(daypart(at(17, 59))).toBe('day');
    expect(daypart(at(18))).toBe('evening');
    expect(daypart(at(22, 59))).toBe('evening');
    expect(daypart(at(23))).toBe('night');
    expect(daypart(at(0))).toBe('night');
    expect(daypart(at(5, 59))).toBe('night');
  });
});

import { describe, expect, it } from 'vitest';
import { chosenScreen, nameScreens, type DisplayLike } from './screens';

const at = (id: number, label: string, x: number, y = 0): DisplayLike => ({
  id,
  label,
  bounds: { x, y, width: 1000, height: 600 },
});

describe('nameScreens', () => {
  it('uses the model, and the side when a monitor reports none', () => {
    expect(nameScreens([at(1, 'VA249', 0), at(2, '', -1000, 88)], 1)).toEqual([
      { id: 1, name: 'VA249', main: true },
      { id: 2, name: 'Left screen', main: false },
    ]);
    expect(nameScreens([at(1, '', 0), at(2, ' ', 0, 600)], 1).map((s) => s.name)).toEqual([
      'Main screen',
      'Bottom screen',
    ]);
  });

  it('tells monitors of the same model apart', () => {
    const three = [at(1, 'DELL', 0), at(2, 'DELL', 1000), at(3, 'DELL', 2000)];
    expect(nameScreens(three, 1).map((s) => s.name)).toEqual([
      'DELL, main',
      'DELL, right',
      'DELL, right 2',
    ]);
  });
});

describe('chosenScreen', () => {
  const both = nameScreens([at(1, 'VA249', 0), at(2, '', -1000)], 1);
  const left = { screen: 'monitor', monitor: { id: 2, name: 'Left screen' } } as const;

  it('is the monitor picked, whichever is main', () => {
    expect(chosenScreen(left, both)?.id).toBe(2);
    expect(chosenScreen({ screen: 'main', monitor: null }, both)?.id).toBe(1);
  });

  it('is left to Koi by default and while the monitor is unplugged', () => {
    expect(chosenScreen({ screen: 'her', monitor: left.monitor }, both)).toBeNull();
    expect(chosenScreen(left, both.slice(0, 1))).toBeNull();
  });

  it('knows a monitor that came back under a new id', () => {
    const back = nameScreens([at(1, 'VA249', 0), at(9, '', -1000)], 1);
    expect(chosenScreen(left, back)?.id).toBe(9);
  });
});

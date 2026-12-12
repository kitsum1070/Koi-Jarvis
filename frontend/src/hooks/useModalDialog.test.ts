import { describe, expect, it } from 'vitest';
import { tabTrapTarget } from './useModalDialog';

const items = ['close', 'first-template', 'last-template'];
const panel = 'panel';

describe('modal Tab trap', () => {
  it('wraps from the last control to the first and back', () => {
    expect(tabTrapTarget(items, 'last-template', panel, false, true)).toBe('close');
    expect(tabTrapTarget(items, 'close', panel, true, true)).toBe('last-template');
  });

  it('lets the browser move focus between controls inside', () => {
    expect(tabTrapTarget(items, 'close', panel, false, true)).toBeNull();
    expect(tabTrapTarget(items, 'last-template', panel, true, true)).toBeNull();
    expect(tabTrapTarget(items, panel, panel, false, true)).toBeNull();
  });

  it('sends Shift+Tab from the panel itself to the last control', () => {
    expect(tabTrapTarget(items, panel, panel, true, true)).toBe('last-template');
  });

  it('pulls focus back in when it has fallen to the page', () => {
    expect(tabTrapTarget(items, 'body', panel, false, false)).toBe('close');
    expect(tabTrapTarget(items, 'body', panel, true, false)).toBe('last-template');
  });

  it('keeps focus on the panel when it has no controls', () => {
    expect(tabTrapTarget([], panel, panel, false, true)).toBe(panel);
  });
});

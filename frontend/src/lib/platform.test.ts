import { describe, expect, it } from 'vitest';
import { isApplePlatform, modKeyLabel, modShortcutLabel } from './platform';

const windows = {
  platform: 'Win32',
  userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36',
};
const android = {
  platform: 'Linux armv81',
  userAgent: 'Mozilla/5.0 (Linux; Android 15; SM-S921B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Mobile Safari/537.36',
};
const linux = { platform: 'Linux x86_64', userAgent: 'Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0' };
const mac = { platform: 'MacIntel', userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 15_0)' };
const iphone = { platform: 'iPhone', userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)' };

describe('modifier key labels', () => {
  it('uses Ctrl on Windows, Android and Linux', () => {
    for (const nav of [windows, android, linux]) {
      expect(isApplePlatform(nav)).toBe(false);
      expect(modKeyLabel(nav)).toBe('Ctrl');
      expect(modShortcutLabel('k', nav)).toBe('Ctrl+K');
    }
  });

  it('uses the Command symbol on Apple platforms', () => {
    for (const nav of [mac, iphone, { platform: 'iPad' }]) {
      expect(isApplePlatform(nav)).toBe(true);
      expect(modKeyLabel(nav)).toBe('⌘');
      expect(modShortcutLabel('k', nav)).toBe('⌘K');
    }
  });

  it('prefers userAgentData and falls back to the user agent string', () => {
    expect(isApplePlatform({ platform: 'MacIntel', userAgentData: { platform: 'Windows' } })).toBe(false);
    expect(isApplePlatform({ userAgentData: { platform: 'macOS' } })).toBe(true);
    expect(isApplePlatform({ userAgent: windows.userAgent })).toBe(false);
    expect(isApplePlatform({ userAgent: mac.userAgent })).toBe(true);
  });

  it('defaults to Ctrl when nothing is known', () => {
    expect(modKeyLabel({})).toBe('Ctrl');
  });
});

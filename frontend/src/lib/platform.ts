/** The parts of `navigator` used to tell Apple platforms from the rest. */
export interface NavigatorLike {
  platform?: string;
  userAgent?: string;
  userAgentData?: { platform?: string };
}

const APPLE_PLATFORM = /mac|iphone|ipad|ipod/i;

function currentNavigator(): NavigatorLike | undefined {
  return typeof navigator === 'undefined' ? undefined : navigator;
}

/** True on macOS, iOS and iPadOS, where Command replaces Ctrl in shortcuts. */
export function isApplePlatform(nav: NavigatorLike | undefined = currentNavigator()): boolean {
  if (!nav) return false;
  const hint = nav.userAgentData?.platform || nav.platform || nav.userAgent || '';
  return APPLE_PLATFORM.test(hint);
}

/** Name of the main shortcut modifier: "⌘" on Apple platforms, "Ctrl" elsewhere. */
export function modKeyLabel(nav?: NavigatorLike): string {
  return isApplePlatform(nav) ? '⌘' : 'Ctrl';
}

/** A modifier shortcut as people expect to read it: "⌘K" on Apple platforms, "Ctrl+K" elsewhere. */
export function modShortcutLabel(key: string, nav?: NavigatorLike): string {
  const upper = key.toUpperCase();
  return isApplePlatform(nav) ? `⌘${upper}` : `Ctrl+${upper}`;
}

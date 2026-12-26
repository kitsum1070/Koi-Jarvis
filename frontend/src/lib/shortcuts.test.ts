import { describe, expect, it, vi } from 'vitest';
import {
  ACTION_SHORTCUTS,
  PAGE_SHORTCUTS,
  createShortcutHandler,
  hasOpenDialog,
  isTextEntryTarget,
  matchShortcut,
  pageTitle,
  shortcutGroups,
  type ShortcutKeyEvent,
} from './shortcuts';

interface FakeElement {
  tagName: string;
  isContentEditable: boolean;
  getAttribute(name: string): string | null;
  parentElement: FakeElement | null;
}

function el(
  tagName: string,
  attrs: Record<string, string> = {},
  parentElement: FakeElement | null = null,
): FakeElement {
  const editable = attrs.contenteditable;
  return {
    tagName: tagName.toUpperCase(),
    isContentEditable:
      (editable !== undefined && editable !== 'false') || Boolean(parentElement?.isContentEditable),
    getAttribute: (name) => attrs[name] ?? null,
    parentElement,
  };
}

const body = el('body');

function keyEvent(key: string, overrides: Partial<ShortcutKeyEvent> = {}): ShortcutKeyEvent {
  return {
    key,
    ctrlKey: false,
    altKey: false,
    metaKey: false,
    shiftKey: false,
    repeat: false,
    isComposing: false,
    keyCode: key.toUpperCase().charCodeAt(0),
    defaultPrevented: false,
    target: body,
    preventDefault: vi.fn(),
    ...overrides,
  };
}

function setup({
  pathname = '/agents',
  overlayOpen = false,
  activeElement = body as unknown,
} = {}) {
  const navigate = vi.fn();
  const focusPage = vi.fn();
  const runAction = vi.fn(() => true);
  const handler = createShortcutHandler({
    navigate,
    getPathname: () => pathname,
    isOverlayOpen: () => overlayOpen,
    getActiveElement: () => activeElement,
    focusPage,
    runAction,
  });
  return { navigate, focusPage, runAction, handler };
}

describe('page shortcut bindings', () => {
  it('binds h to the dashboard and c to chat', () => {
    expect(PAGE_SHORTCUTS.find((s) => s.key === 'h')?.path).toBe('/dashboard');
    expect(PAGE_SHORTCUTS.find((s) => s.key === 'c')?.path).toBe('/');
  });

  it('keeps keys single lower-case characters with no duplicates', () => {
    const keys = PAGE_SHORTCUTS.map((s) => s.key);
    expect(new Set(keys).size).toBe(keys.length);
    for (const key of keys) expect(key).toMatch(/^[a-z0-9]$/);
  });

  it('gives every page a key and never reuses one for an action', () => {
    const paths = PAGE_SHORTCUTS.map((s) => s.path);
    for (const path of ['/', '/dashboard', '/reminders', '/ig-digest', '/data-sources', '/agents', '/insights', '/logs', '/settings', '/get-started']) {
      expect(paths).toContain(path);
    }
    const all = [...PAGE_SHORTCUTS, ...ACTION_SHORTCUTS].map((s) => s.key);
    expect(new Set(all).size).toBe(all.length);
  });

  it('names the browser tab after the page', () => {
    expect(pageTitle('/dashboard')).toBe('Dashboard · Koi-Jarvis');
    expect(pageTitle('/ig-digest/')).toBe('IG Digest · Koi-Jarvis');
    expect(pageTitle('/')).toBe('Chat · Koi-Jarvis');
    expect(pageTitle('/nowhere')).toBe('Koi-Jarvis');
  });
});

describe('page shortcut handler', () => {
  it('opens the dashboard on h and chat on c', () => {
    const fromChat = setup({ pathname: '/' });
    const h = keyEvent('h');
    fromChat.handler(h);
    expect(fromChat.navigate).toHaveBeenCalledWith('/dashboard');
    expect(h.preventDefault).toHaveBeenCalled();

    const fromDashboard = setup({ pathname: '/dashboard' });
    fromDashboard.handler(keyEvent('c'));
    expect(fromDashboard.navigate).toHaveBeenCalledWith('/');
  });

  it('still works with Caps Lock on', () => {
    const { navigate, handler } = setup();
    handler(keyEvent('H'));
    handler(keyEvent('C'));
    expect(navigate.mock.calls).toEqual([['/dashboard'], ['/']]);
  });

  it('takes the keyboard to the content of the page already open', () => {
    for (const [pathname, key] of [['/dashboard', 'h'], ['/dashboard/', 'h'], ['/', 'c']]) {
      const { navigate, focusPage, handler } = setup({ pathname });
      const event = keyEvent(key);
      handler(event);
      expect(navigate).not.toHaveBeenCalled();
      expect(focusPage).toHaveBeenCalledTimes(1);
      expect(event.preventDefault).toHaveBeenCalled();
    }
  });

  it('opens every other page from its key', () => {
    for (const page of PAGE_SHORTCUTS.filter((s) => s.path !== '/agents')) {
      const { navigate, handler } = setup();
      handler(keyEvent(page.key));
      expect(navigate).toHaveBeenCalledWith(page.path);
    }
  });

  it.each([
    ['Ctrl', { ctrlKey: true }],
    ['Alt', { altKey: true }],
    ['Meta', { metaKey: true }],
    ['Shift', { shiftKey: true, key: 'H' }],
    ['AltGr', { ctrlKey: true, altKey: true }],
    ['key repeat', { repeat: true }],
    ['IME composition', { isComposing: true }],
    ['IME processing key', { keyCode: 229 }],
    ['an event another handler consumed', { defaultPrevented: true }],
  ] as const)('ignores h with %s', (_label, overrides) => {
    const { navigate, handler } = setup();
    const event = keyEvent('h', overrides);
    handler(event);
    expect(navigate).not.toHaveBeenCalled();
    expect(event.preventDefault).not.toHaveBeenCalled();
  });

  it('ignores keys that are not bound', () => {
    const { navigate, handler } = setup();
    for (const key of ['x', 'Enter', 'Escape', 'Process', 'Dead']) handler(keyEvent(key));
    expect(navigate).not.toHaveBeenCalled();
  });

  it('never fires while typing in a text field', () => {
    const textBox = el('div', { role: 'textbox' }, body);
    const targets = [
      el('input', { type: 'text' }, body),
      el('input', { type: 'search' }, body),
      el('textarea', {}, body),
      el('select', {}, body),
      el('div', { contenteditable: 'true' }, body),
      el('p', {}, el('div', { contenteditable: '' }, body)),
      textBox,
      el('span', {}, textBox),
      el('div', { role: 'combobox' }, body),
      el('div', { role: 'searchbox' }, body),
    ];
    for (const target of targets) {
      const { navigate, handler } = setup();
      const event = keyEvent('h', { target });
      handler(event);
      handler(keyEvent('c', { target }));
      expect(navigate).not.toHaveBeenCalled();
      expect(event.preventDefault).not.toHaveBeenCalled();
    }
  });

  it('checks the focused element as well as the event target', () => {
    const { navigate, handler } = setup({ activeElement: el('textarea', {}, body) });
    handler(keyEvent('h'));
    expect(navigate).not.toHaveBeenCalled();
  });

  it('looks inside shadow roots through the composed path', () => {
    const host = el('my-editor', {}, body);
    const inner = el('input', {}, null);
    const { navigate, handler } = setup({ activeElement: host });
    handler(keyEvent('h', { target: host, composedPath: () => [inner, host, body] }));
    expect(navigate).not.toHaveBeenCalled();
  });

  it('fires when a button or link has focus', () => {
    const { navigate, handler } = setup();
    handler(keyEvent('h', { target: el('button', {}, body) }));
    handler(keyEvent('c', { target: el('a', { href: '/' }, body) }));
    expect(navigate.mock.calls).toEqual([['/dashboard'], ['/']]);
  });

  it('does nothing while the palette, a modal or a dialog is open', () => {
    const { navigate, handler } = setup({ overlayOpen: true });
    const event = keyEvent('h');
    handler(event);
    expect(navigate).not.toHaveBeenCalled();
    expect(event.preventDefault).not.toHaveBeenCalled();
  });
});

describe('matchShortcut', () => {
  it('returns the binding for a plain key press', () => {
    const page = matchShortcut(keyEvent('h'));
    expect(page?.kind === 'page' && page.shortcut.path).toBe('/dashboard');
    expect(matchShortcut(keyEvent('k', { ctrlKey: true }))).toBeNull();
  });

  it('allows Shift for "?" and "/", which need it on many layouts', () => {
    const help = matchShortcut(keyEvent('?', { shiftKey: true }));
    expect(help?.kind === 'action' && help.shortcut.action).toBe('help');
    const search = matchShortcut(keyEvent('/', { shiftKey: true }));
    expect(search?.kind === 'action' && search.shortcut.action).toBe('search');
    expect(matchShortcut(keyEvent('N', { shiftKey: true }))).toBeNull();
  });
});

describe('action keys', () => {
  it.each([
    ['n', 'new-chat'],
    ['/', 'search'],
    ['j', 'next-item'],
    ['k', 'previous-item'],
    ['?', 'help'],
  ] as const)('%s runs %s', (key, action) => {
    const { navigate, runAction, handler } = setup();
    const event = keyEvent(key, { shiftKey: key === '?' });
    handler(event);
    expect(runAction).toHaveBeenCalledWith(action);
    expect(event.preventDefault).toHaveBeenCalled();
    expect(navigate).not.toHaveBeenCalled();
  });

  it('leaves the key to the browser when the page has nothing for it', () => {
    const { runAction, handler } = setup();
    runAction.mockReturnValue(false);
    const event = keyEvent('j');
    handler(event);
    expect(event.preventDefault).not.toHaveBeenCalled();
  });

  it('never runs while typing or under a dialog', () => {
    const typing = setup({ activeElement: el('input', {}, body) });
    typing.handler(keyEvent('n'));
    expect(typing.runAction).not.toHaveBeenCalled();
    const dialog = setup({ overlayOpen: true });
    dialog.handler(keyEvent('?', { shiftKey: true }));
    expect(dialog.runAction).not.toHaveBeenCalled();
  });
});

describe('robustness and the off switch', () => {
  it('ignores keydowns without a key, such as Chrome autofill, even in inputs', () => {
    const input = el('input', {}, body);
    for (const target of [body, input]) {
      const { navigate, handler } = setup();
      const event = keyEvent('h', { target, key: undefined });
      expect(() => handler(event)).not.toThrow();
      expect(() => matchShortcut(event)).not.toThrow();
      expect(navigate).not.toHaveBeenCalled();
    }
  });

  it('reads the path at each key press, so quick presses are not lost', () => {
    let pathname = '/agents';
    const navigate = vi.fn((path: string) => { pathname = path; });
    const handler = createShortcutHandler({
      navigate,
      getPathname: () => pathname,
      isOverlayOpen: () => false,
    });
    handler(keyEvent('h'));
    handler(keyEvent('h'));
    handler(keyEvent('c'));
    expect(navigate.mock.calls).toEqual([['/dashboard'], ['/']]);
  });

  it('does nothing while shortcuts are turned off and checks the setting live', () => {
    let enabled = false;
    const navigate = vi.fn();
    const handler = createShortcutHandler({
      navigate,
      getPathname: () => '/agents',
      isOverlayOpen: () => false,
      isEnabled: () => enabled,
    });
    const event = keyEvent('h');
    handler(event);
    expect(navigate).not.toHaveBeenCalled();
    expect(event.preventDefault).not.toHaveBeenCalled();
    enabled = true;
    handler(keyEvent('h'));
    expect(navigate).toHaveBeenCalledWith('/dashboard');
  });

  it('lists single keys in the shortcuts table only while they are on', () => {
    const ctrl = (key: string) => `Ctrl+${key.toUpperCase()}`;
    const on = shortcutGroups(true, ctrl);
    const off = shortcutGroups(false, ctrl);
    const keysOf = (groups: typeof on) => groups.flatMap((g) => g.rows.flatMap((r) => r.keys));
    expect(keysOf(on)).toEqual(expect.arrayContaining(['C', 'H', 'I', 'N', '/', 'J', 'K', '?', 'Ctrl+K']));
    expect(keysOf(off)).toContain('Ctrl+K');
    expect(keysOf(off)).not.toContain('H');
    expect(keysOf(off)).not.toContain('?');
  });
});

describe('isTextEntryTarget', () => {
  it('treats missing and non-element targets as not editable', () => {
    expect(isTextEntryTarget(null)).toBe(false);
    expect(isTextEntryTarget(undefined)).toBe(false);
    expect(isTextEntryTarget({})).toBe(false);
    expect(isTextEntryTarget(el('div', { contenteditable: 'false' }, body))).toBe(false);
  });
});

describe('hasOpenDialog', () => {
  const rendered = { getClientRects: () => [{}] };
  const hidden = { getClientRects: () => [] };

  it('reports dialogs that are on screen', () => {
    const selectors: string[] = [];
    const root = {
      querySelectorAll: (s: string) => {
        selectors.push(s);
        return [hidden, rendered];
      },
    };
    expect(hasOpenDialog(root)).toBe(true);
    expect(selectors[0]).toContain('[role="dialog"]');
    expect(selectors[0]).toContain('[aria-modal="true"]');
    expect(selectors[0]).toContain('dialog[open]');
  });

  it('ignores hidden or absent dialogs', () => {
    expect(hasOpenDialog({ querySelectorAll: () => [hidden] })).toBe(false);
    expect(hasOpenDialog({ querySelectorAll: () => [] })).toBe(false);
  });
});

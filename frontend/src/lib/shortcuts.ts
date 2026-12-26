/**
 * Keyboard shortcuts. These lists are the only place the bindings live: the
 * global key listener, the sidebar hints, the shortcuts dialog, Settings and
 * the Get Started page all read from them, so a new row here is enough to add
 * another one.
 */
export interface PageShortcut {
  /** Lower-case key, compared with KeyboardEvent.key. */
  key: string;
  /** Route the key opens. */
  path: string;
  /** Page name shown beside the key. */
  label: string;
}

/** Every page in the app, in sidebar order, with the key that opens it. */
export const PAGE_SHORTCUTS: readonly PageShortcut[] = [
  { key: 'c', path: '/', label: 'Chat' },
  { key: 'h', path: '/dashboard', label: 'Dashboard' },
  { key: 'r', path: '/reminders', label: 'Reminders' },
  { key: 'i', path: '/ig-digest', label: 'IG Digest' },
  { key: 'd', path: '/data-sources', label: 'Data Sources' },
  { key: 'a', path: '/agents', label: 'Agents' },
  { key: 'u', path: '/insights', label: 'Insights' },
  { key: 'l', path: '/logs', label: 'Logs' },
  { key: 's', path: '/settings', label: 'Settings' },
  { key: 'g', path: '/get-started', label: 'Get Started' },
];

export type ShortcutAction =
  | 'new-chat'
  | 'search'
  | 'next-item'
  | 'previous-item'
  | 'translate'
  | 'help';

export interface ActionShortcut {
  key: string;
  action: ShortcutAction;
  /** What the key does, shown in the shortcuts dialog. */
  label: string;
}

/** Single keys that act on the current page rather than open one. */
export const ACTION_SHORTCUTS: readonly ActionShortcut[] = [
  { key: 'n', action: 'new-chat', label: 'New chat' },
  { key: '/', action: 'search', label: 'Search this page, or your chats' },
  { key: 'j', action: 'next-item', label: 'Next item in a list (reels, traces, agents)' },
  { key: 'k', action: 'previous-item', label: 'Previous item in a list' },
  { key: 't', action: 'translate', label: 'Translate the selected text, or the word under the pointer' },
  { key: '?', action: 'help', label: 'Show keyboard shortcuts' },
];

export function shortcutForPath(path: string): PageShortcut | undefined {
  return PAGE_SHORTCUTS.find((s) => s.path === path);
}

/** Key shown to people, for example "H". */
export function shortcutKeyLabel(shortcut: { key: string }): string {
  return shortcut.key.toUpperCase();
}

/** Page title for the browser tab, for example "Dashboard · Koi-Jarvis". */
export function pageTitle(path: string): string {
  const page = PAGE_SHORTCUTS.find((s) => s.path === normalisePath(path));
  return page ? `${page.label} · Koi-Jarvis` : 'Koi-Jarvis';
}

export interface ShortcutRow {
  keys: string[];
  label: string;
}

export interface ShortcutGroup {
  title: string;
  rows: ShortcutRow[];
}

/**
 * Every shortcut grouped for the shortcuts dialog and the Get Started page.
 * Single-key groups are left out while they are turned off in Settings.
 */
export function shortcutGroups(singleKeysEnabled: boolean, modKey: (key: string) => string): ShortcutGroup[] {
  const always: ShortcutGroup[] = [
    {
      title: 'Anywhere',
      rows: [
        { keys: [modKey('k')], label: 'Choose a model' },
        { keys: [modKey('i')], label: 'Show or hide the system panel' },
        { keys: ['Tab'], label: 'First press on a page: skip to its content' },
        { keys: ['Esc'], label: 'Close a dialog or menu, or leave the message box' },
      ],
    },
    {
      title: 'Message box',
      rows: [
        { keys: ['Enter'], label: 'Send' },
        { keys: ['Shift+Enter'], label: 'New line' },
      ],
    },
    {
      title: 'Lists and tabs',
      rows: [
        { keys: ['↑', '↓'], label: 'Move through chats, traces and model results' },
        { keys: ['←', '→'], label: 'Switch tabs' },
      ],
    },
  ];
  if (!singleKeysEnabled) return always;
  return [
    {
      title: 'Go to a page (when you are not typing)',
      rows: PAGE_SHORTCUTS.map((s) => ({ keys: [shortcutKeyLabel(s)], label: s.label })),
    },
    {
      title: 'On the page',
      rows: [
        ...ACTION_SHORTCUTS.map((s) => ({ keys: [s.key === '?' ? '?' : shortcutKeyLabel(s)], label: s.label })),
        { keys: ['C'], label: 'On Chat: jump to the message box' },
      ],
    },
    ...always,
  ];
}

/** The parts of a KeyboardEvent the shortcut handler reads. */
export interface ShortcutKeyEvent {
  /** Missing on some synthetic keydowns, such as Chrome autofill. */
  key?: string;
  ctrlKey: boolean;
  altKey: boolean;
  metaKey: boolean;
  shiftKey: boolean;
  repeat: boolean;
  isComposing: boolean;
  keyCode: number;
  defaultPrevented: boolean;
  target: unknown;
  composedPath?: () => unknown[];
  preventDefault(): void;
}

export type ShortcutMatch =
  | { kind: 'page'; shortcut: PageShortcut }
  | { kind: 'action'; shortcut: ActionShortcut };

/**
 * Returns the shortcut for a plain key press, or null. Any modifier, key
 * repeat or IME composition rules the press out. Caps Lock only changes the
 * case of `key`, so it is folded away. Shift counts as a modifier for letters,
 * but "/" and "?" need Shift on many layouts, so it is allowed for them.
 */
export function matchShortcut(event: ShortcutKeyEvent): ShortcutMatch | null {
  if (typeof event.key !== 'string') return null;
  if (event.defaultPrevented || event.repeat) return null;
  // keyCode 229 marks keys an IME is still processing in some browsers.
  if (event.isComposing || event.keyCode === 229) return null;
  if (event.ctrlKey || event.altKey || event.metaKey) return null;
  const isLetter = /^[a-z]$/i.test(event.key);
  if (isLetter && event.shiftKey) return null;
  const key = isLetter ? event.key.toLowerCase() : event.key;
  const page = PAGE_SHORTCUTS.find((s) => s.key === key);
  if (page) return { kind: 'page', shortcut: page };
  const action = ACTION_SHORTCUTS.find((s) => s.key === key);
  if (action) return { kind: 'action', shortcut: action };
  return null;
}

interface ElementLike {
  tagName?: string;
  isContentEditable?: boolean;
  getAttribute?(name: string): string | null;
  parentElement?: ElementLike | null;
}

/** Widgets where letter keys type text or jump between items. */
const TEXT_ENTRY_ROLES = new Set([
  'textbox',
  'searchbox',
  'combobox',
  'spinbutton',
  'listbox',
  'menu',
  'menubar',
]);

/**
 * True when the element, or one of its ancestors, takes typed text: form
 * fields, contenteditable regions and ARIA text box or combobox widgets.
 */
export function isTextEntryTarget(target: unknown): boolean {
  let node = (target && typeof target === 'object' ? target : null) as ElementLike | null;
  while (node) {
    if (node.isContentEditable) return true;
    const tag = node.tagName?.toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select') return true;
    const editable = node.getAttribute?.('contenteditable');
    if (editable != null && editable.toLowerCase() !== 'false') return true;
    const roles = node.getAttribute?.('role')?.toLowerCase().split(/\s+/) ?? [];
    if (roles.some((role) => TEXT_ENTRY_ROLES.has(role))) return true;
    node = node.parentElement ?? null;
  }
  return false;
}

const OPEN_DIALOG_SELECTOR =
  'dialog[open], [role="dialog"], [role="alertdialog"], [aria-modal="true"]';

interface DialogRoot {
  querySelectorAll(selectors: string): ArrayLike<{ getClientRects(): ArrayLike<unknown> }>;
}

/** True when a rendered dialog or modal is present in the document. */
export function hasOpenDialog(root: DialogRoot): boolean {
  return Array.from(root.querySelectorAll(OPEN_DIALOG_SELECTOR)).some(
    (el) => el.getClientRects().length > 0,
  );
}

/** The focused element, following focus into open shadow roots. */
export function deepActiveElement(doc: Document): Element | null {
  let el = doc.activeElement;
  while (el?.shadowRoot?.activeElement) el = el.shadowRoot.activeElement;
  return el;
}

export function normalisePath(path: string): string {
  return path.replace(/\/+$/, '') || '/';
}

export interface ShortcutDeps {
  navigate(path: string): void;
  /** Path at the moment of the key press, not from the last render. */
  getPathname(): string;
  /** True while the model picker, a modal or a dialog is open. */
  isOverlayOpen(): boolean;
  getActiveElement?(): unknown;
  /** False when single-key shortcuts are turned off in Settings. */
  isEnabled?(): boolean;
  /** Puts the keyboard at the start of the open page (its main box or heading). */
  focusPage?(): void;
  /** Runs an action key; returns false when the page has nothing for it. */
  runAction?(action: ShortcutAction): boolean;
}

/** Builds the window keydown listener for the single-key shortcuts. */
export function createShortcutHandler(deps: ShortcutDeps) {
  return (event: ShortcutKeyEvent): void => {
    if (deps.isEnabled && !deps.isEnabled()) return;
    const match = matchShortcut(event);
    if (!match) return;
    const origin = event.composedPath?.()[0] ?? event.target;
    if (isTextEntryTarget(origin) || isTextEntryTarget(deps.getActiveElement?.())) return;
    if (deps.isOverlayOpen()) return;
    if (match.kind === 'action') {
      if (deps.runAction?.(match.shortcut.action)) event.preventDefault();
      return;
    }
    event.preventDefault();
    if (normalisePath(deps.getPathname()) === match.shortcut.path) {
      // Already here: the key takes you to the page's content instead.
      deps.focusPage?.();
      return;
    }
    deps.navigate(match.shortcut.path);
  };
}

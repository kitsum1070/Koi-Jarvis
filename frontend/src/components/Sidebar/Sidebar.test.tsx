import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const state = vi.hoisted(() => ({ sidebarOpen: true, pageShortcutsEnabled: true, morePagesOpen: false }));

vi.mock('../../lib/store', () => ({
  useAppStore: (selector: (s: Record<string, unknown>) => unknown) => selector({
    sidebarOpen: state.sidebarOpen,
    toggleSidebar: vi.fn(),
    createConversation: vi.fn(),
    selectedModel: 'qwen3.5:4b',
    serverInfo: null,
    setCommandPaletteOpen: vi.fn(),
    setShortcutHelpOpen: vi.fn(),
    modelLoading: false,
    deepResearch: false,
    settings: { theme: 'dark', pageShortcutsEnabled: state.pageShortcutsEnabled, morePagesOpen: state.morePagesOpen },
    togglePart: vi.fn(),
    updateSettings: vi.fn(),
    messages: [],
  }),
}));
vi.mock('./ConversationList', () => ({ ConversationList: () => null }));
vi.mock('../../hooks/useNewChat', () => ({ useNewChat: () => vi.fn() }));

import { Sidebar } from './Sidebar';

function render(): string {
  return renderToStaticMarkup(
    <MemoryRouter initialEntries={['/agents']}>
      <Sidebar />
    </MemoryRouter>,
  );
}

function navLink(html: string, label: string): string {
  const match = html.match(new RegExp(`<a [^>]*>(?:(?!</a>).)*>${label}<(?:(?!</a>).)*</a>`));
  return match?.[0] ?? '';
}

beforeEach(() => {
  state.sidebarOpen = true;
  state.pageShortcutsEnabled = true;
  state.morePagesOpen = false;
  vi.stubGlobal('navigator', { platform: 'Win32', userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)' });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('sidebar shortcut hints', () => {
  it('shows the key for each page beside it', () => {
    const html = render();

    const chat = navLink(html, 'Chat');
    const dashboard = navLink(html, 'Dashboard');
    expect(chat).toContain('aria-keyshortcuts="c"');
    expect(chat).toContain('title="Keyboard shortcut: C"');
    expect(chat).toMatch(/<kbd aria-hidden="true"[^>]*>C<\/kbd>/);
    expect(dashboard).toContain('aria-keyshortcuts="h"');
    expect(dashboard).toMatch(/<kbd aria-hidden="true"[^>]*>H<\/kbd>/);
    expect(navLink(html, 'IG Digest')).toMatch(/<kbd aria-hidden="true"[^>]*>I<\/kbd>/);
    expect(navLink(html, 'Settings')).toContain('aria-keyshortcuts="s"');
  });

  it('renders pages as links and marks the open one', () => {
    const html = render();
    expect(navLink(html, 'Agents')).toContain('href="/agents"');
    expect(navLink(html, 'Agents')).toContain('aria-current="page"');
    expect(navLink(html, 'Chat')).not.toContain('aria-current');
    expect(html).toContain('<nav aria-label="Pages"');
  });

  it('names the icon buttons and the chat search', () => {
    const html = render();
    expect(html).toContain('aria-label="New chat"');
    expect(html).toContain('aria-label="Keyboard shortcuts"');
    expect(html).toContain('aria-label="Search chats"');
    expect(html).toMatch(/qwen3\.5:4b<\/span><\/div><span class="sr-only">, choose a model<\/span>/);
  });

  it('hides the badges, tooltips and aria-keyshortcuts when shortcuts are off', () => {
    state.pageShortcutsEnabled = false;
    const html = render();
    // Only single keys go quiet; Ctrl+K on the model chip still works.
    expect(html).not.toMatch(/aria-keyshortcuts="[^"]{1}"/);
    expect(html).toContain('aria-keyshortcuts="Control+K"');
    expect(html).not.toContain('Keyboard shortcut:');
    expect(navLink(html, 'Chat')).not.toContain('<kbd');
    expect(navLink(html, 'Dashboard')).not.toContain('<kbd');
  });

  it('draws badge text in a colour mixed from the main text colour', () => {
    const kbds = render().match(/<kbd[^>]*>/g) ?? [];
    expect(kbds.length).toBe(7);
    for (const kbd of kbds) {
      expect(kbd).toContain('color-mix(in srgb, var(--color-text) 70%, var(--color-bg-tertiary))');
      expect(kbd).not.toContain('--color-text-tertiary');
    }
  });
});

describe('less used pages', () => {
  const HIDDEN = ['Data Sources', 'Insights', 'Logs', 'Get Started'];

  it('are folded away, apart from the open one', () => {
    const html = render();
    expect(html).toContain('aria-expanded="false" aria-controls="more-pages"');
    expect(navLink(html, 'Agents')).toContain('aria-current="page"');
    for (const label of HIDDEN) expect(navLink(html, label)).toBe('');
  });

  it('are all there once opened', () => {
    state.morePagesOpen = true;
    const html = render();
    expect(html).toContain('aria-expanded="true" aria-controls="more-pages"');
    for (const label of HIDDEN) expect(navLink(html, label)).toContain('aria-keyshortcuts=');
  });
});

describe('model chip hint', () => {
  it('shows Ctrl+K on Windows', () => {
    const html = render();
    expect(html).toContain('>Ctrl+K</kbd>');
    expect(html).not.toContain('⌘');
  });

  it('shows the Command symbol on a Mac', () => {
    vi.stubGlobal('navigator', { platform: 'MacIntel', userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 15_0)' });
    expect(render()).toContain('>⌘K</kbd>');
  });
});

describe('collapsed sidebar', () => {
  it('is inert while collapsed and the show button has a name', () => {
    state.sidebarOpen = false;
    const html = render();
    expect(html).toMatch(/<aside inert=""/);
    expect(html).toContain('aria-label="Show sidebar"');
  });

  it('is interactive while open', () => {
    const html = render();
    expect(html).not.toMatch(/<aside[^>]*inert/);
    expect(html).toContain('aria-label="Hide sidebar"');
    expect(html).not.toContain('aria-label="Show sidebar"');
  });
});

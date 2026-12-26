import { useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router';
import {
  MessageSquare,
  Plus,
  LayoutDashboard,
  Activity,
  Bell,
  Settings,
  Search,
  PanelLeftClose,
  PanelLeft,
  Cpu,
  Rocket,
  Bot,
  Sun,
  Moon,
  Monitor,
  Loader2,
  ScrollText,
  Database,
  Clapperboard,
  Keyboard,
  ChevronRight,
  type LucideIcon,
} from 'lucide-react';
import { ConversationList } from './ConversationList';
import { useAppStore } from '../../lib/store';
import { shortcutForPath, shortcutKeyLabel } from '../../lib/shortcuts';
import { CHAT_SEARCH_ATTR } from '../../lib/keyboard-nav';
import { useNewChat } from '../../hooks/useNewChat';
import { modShortcutLabel } from '../../lib/platform';

// Key badges mix the text colour into their background so the small
// letters stay above 4.5:1 contrast in both themes.
const KBD_STYLE = {
  background: 'var(--color-bg-tertiary)',
  color: 'color-mix(in srgb, var(--color-text) 70%, var(--color-bg-tertiary))',
};

interface Page {
  path: string;
  icon: LucideIcon;
  label: string;
}

const EVERYDAY_PAGES: Page[] = [
  { path: '/', icon: MessageSquare, label: 'Chat' },
  { path: '/dashboard', icon: LayoutDashboard, label: 'Dashboard' },
  { path: '/reminders', icon: Bell, label: 'Reminders' },
  { path: '/ig-digest', icon: Clapperboard, label: 'IG Digest' },
  { path: '/settings', icon: Settings, label: 'Settings' },
];

/** Pages for setting things up or looking into them, folded away until asked for. */
const MORE_PAGES: Page[] = [
  { path: '/agents', icon: Bot, label: 'Agents' },
  { path: '/data-sources', icon: Database, label: 'Data Sources' },
  { path: '/insights', icon: Activity, label: 'Insights' },
  { path: '/logs', icon: ScrollText, label: 'Logs' },
  { path: '/get-started', icon: Rocket, label: 'Get Started' },
];

function PageLink({ page, active, showKey }: { page: Page; active: boolean; showKey: boolean }) {
  const shortcut = showKey ? shortcutForPath(page.path) : undefined;
  return (
    <Link
      to={page.path}
      onClick={() => { if (window.matchMedia?.('(max-width: 767px)').matches) useAppStore.getState().setSidebarOpen(false); }}
      aria-current={active ? 'page' : undefined}
      aria-keyshortcuts={shortcut?.key}
      title={shortcut ? `Keyboard shortcut: ${shortcutKeyLabel(shortcut)}` : undefined}
      className="relative flex items-center gap-3 px-3 py-1.5 rounded-lg text-sm transition-colors w-full text-left cursor-pointer"
      style={{
        background: active ? 'var(--color-accent-subtle)' : 'transparent',
        color: active ? 'var(--color-text)' : 'var(--color-text-secondary)',
        fontWeight: active ? 500 : 400,
      }}
      onMouseEnter={(e) => {
        if (!active) e.currentTarget.style.background = 'var(--color-bg-secondary)';
      }}
      onMouseLeave={(e) => {
        if (!active) e.currentTarget.style.background = 'transparent';
      }}
    >
      {active && (
        <span
          aria-hidden="true"
          className="absolute left-0 top-1.5 bottom-1.5 w-[2px] rounded-full"
          style={{
            background: 'var(--color-accent)',
            boxShadow: '0 0 8px var(--color-accent-glow)',
          }}
        />
      )}
      <page.icon size={16} style={active ? { color: 'var(--color-accent)' } : undefined} />
      {page.label}
      {shortcut && (
        <kbd
          aria-hidden="true"
          className="ml-auto text-[10px] px-1.5 py-0.5 rounded font-mono"
          style={KBD_STYLE}
        >
          {shortcutKeyLabel(shortcut)}
        </kbd>
      )}
    </Link>
  );
}

export function Sidebar() {
  const location = useLocation();
  const [searchQuery, setSearchQuery] = useState('');

  const sidebarOpen = useAppStore((s) => s.sidebarOpen);
  const storeToggleSidebar = useAppStore((s) => s.toggleSidebar);

  // The sidebar is inert while collapsed, so focus on its hide button would
  // be lost. Hand focus to the matching show or hide button instead.
  const showButtonRef = useRef<HTMLButtonElement>(null);
  const hideButtonRef = useRef<HTMLButtonElement>(null);
  const moveFocusAfterToggle = useRef(false);
  const toggleSidebar = () => {
    moveFocusAfterToggle.current = true;
    storeToggleSidebar();
  };
  useEffect(() => {
    if (!moveFocusAfterToggle.current) return;
    moveFocusAfterToggle.current = false;
    (sidebarOpen ? hideButtonRef : showButtonRef).current?.focus();
  }, [sidebarOpen]);
  const selectedModel = useAppStore((s) => s.selectedModel);
  const serverInfo = useAppStore((s) => s.serverInfo);
  const setCommandPaletteOpen = useAppStore((s) => s.setCommandPaletteOpen);
  const setShortcutHelpOpen = useAppStore((s) => s.setShortcutHelpOpen);
  const modelLoading = useAppStore((s) => s.modelLoading);
  const deepResearch = useAppStore((s) => s.deepResearch);

  const settings = useAppStore((s) => s.settings);
  const updateSettings = useAppStore((s) => s.updateSettings);

  const ThemeIcon = settings.theme === 'light' ? Sun : settings.theme === 'dark' ? Moon : Monitor;
  const nextTheme = settings.theme === 'light' ? 'dark' : settings.theme === 'dark' ? 'system' : 'light';

  const handleNewChat = useNewChat();
  const singleKeys = settings.pageShortcutsEnabled;
  const modelName = deepResearch ? 'Deep Research' : selectedModel || serverInfo?.model || 'Select model';

  const togglePart = useAppStore((s) => s.togglePart);
  const moreOpen = settings.morePagesOpen;
  // The open page keeps its place in the list while the rest is folded away.
  const morePages = MORE_PAGES.filter((page) => moreOpen || page.path === location.pathname);
  const pageLink = (page: Page) => (
    <PageLink key={page.path} page={page} active={location.pathname === page.path} showKey={singleKeys} />
  );

  return (
    <>
      {/* Collapse button when sidebar is closed */}
      {!sidebarOpen && (
        <button
          ref={showButtonRef}
          onClick={toggleSidebar}
          aria-label="Show sidebar"
          className="absolute top-3 left-3 z-30 p-2 rounded-lg transition-colors cursor-pointer"
          style={{ color: 'var(--color-text-secondary)', background: 'var(--color-bg-secondary)' }}
          onMouseEnter={(e) => (e.currentTarget.style.background = 'var(--color-bg-tertiary)')}
          onMouseLeave={(e) => (e.currentTarget.style.background = 'var(--color-bg-secondary)')}
        >
          <PanelLeft size={18} />
        </button>
      )}

      <aside
        inert={!sidebarOpen}
        className={`
          flex flex-col h-full shrink-0 transition-all duration-200 ease-in-out overflow-hidden
          fixed md:relative z-30
          ${sidebarOpen ? 'w-[260px]' : 'w-0'}
        `}
        style={{
          background: 'var(--color-sidebar)',
          backdropFilter: 'blur(20px)',
          WebkitBackdropFilter: 'blur(20px)',
          borderRight: sidebarOpen ? '1px solid var(--color-border)' : 'none',
        }}
      >
        <div className="flex flex-col h-full w-[260px]">
          {/* Header */}
          <div className="flex items-center justify-between px-3 pt-3 pb-2">
            <button
              ref={hideButtonRef}
              onClick={toggleSidebar}
              aria-label="Hide sidebar"
              className="p-2 rounded-lg transition-colors cursor-pointer"
              style={{ color: 'var(--color-text-secondary)' }}
              onMouseEnter={(e) => (e.currentTarget.style.background = 'var(--color-bg-tertiary)')}
              onMouseLeave={(e) => (e.currentTarget.style.background = 'transparent')}
            >
              <PanelLeftClose size={18} />
            </button>
            <div className="flex items-center gap-1">
              <button
                onClick={() => updateSettings({ theme: nextTheme })}
                className="p-2 rounded-lg transition-colors cursor-pointer"
                style={{ color: 'var(--color-text-secondary)' }}
                onMouseEnter={(e) => (e.currentTarget.style.background = 'var(--color-bg-tertiary)')}
                onMouseLeave={(e) => (e.currentTarget.style.background = 'transparent')}
                title={`Theme: ${settings.theme}. Switch to ${nextTheme}`}
                aria-label={`Theme: ${settings.theme}. Switch to ${nextTheme}`}
              >
                <ThemeIcon size={16} />
              </button>
              <button
                onClick={handleNewChat}
                className="p-2 rounded-lg transition-colors cursor-pointer"
                style={{ color: 'var(--color-text-secondary)' }}
                onMouseEnter={(e) => (e.currentTarget.style.background = 'var(--color-bg-tertiary)')}
                onMouseLeave={(e) => (e.currentTarget.style.background = 'transparent')}
                title={singleKeys ? 'New chat (N)' : 'New chat'}
                aria-label="New chat"
                aria-keyshortcuts={singleKeys ? 'n' : undefined}
              >
                <Plus size={18} />
              </button>
              <button
                onClick={() => setShortcutHelpOpen(true)}
                className="p-2 rounded-lg transition-colors cursor-pointer"
                style={{ color: 'var(--color-text-secondary)' }}
                onMouseEnter={(e) => (e.currentTarget.style.background = 'var(--color-bg-tertiary)')}
                onMouseLeave={(e) => (e.currentTarget.style.background = 'transparent')}
                title={singleKeys ? 'Keyboard shortcuts (?)' : 'Keyboard shortcuts'}
                aria-label="Keyboard shortcuts"
                aria-keyshortcuts={singleKeys ? '?' : undefined}
              >
                <Keyboard size={16} />
              </button>
            </div>
          </div>

          {/* Model badge */}
          <button
            onClick={() => setCommandPaletteOpen(true)}
            aria-keyshortcuts="Control+K"
            className="mx-3 mb-2 flex items-center gap-2 px-3 py-2 rounded-lg text-xs transition-colors cursor-pointer"
            style={{
              background: 'var(--color-bg-secondary)',
              color: 'var(--color-text-secondary)',
              border: '1px solid var(--color-border)',
            }}
            onMouseEnter={(e) => (e.currentTarget.style.background = 'var(--color-bg-tertiary)')}
            onMouseLeave={(e) => (e.currentTarget.style.background = 'var(--color-bg-secondary)')}
          >
            {modelLoading ? (
              <Loader2 size={14} className="animate-spin" style={{ color: 'var(--color-accent)' }} />
            ) : (
              <Cpu size={14} />
            )}
            <div className="flex-1 min-w-0">
              <span
                className="truncate block text-left"
                style={{ color: deepResearch ? 'var(--color-accent)' : 'var(--color-text)' }}
              >
                {modelName}
              </span>
              {modelLoading && (
                <span className="text-[10px] block text-left" style={{ color: 'var(--color-accent)' }}>
                  Loading model...
                </span>
              )}
            </div>
            <span className="sr-only">, choose a model</span>
            {!modelLoading && (
              <kbd aria-hidden="true" className="text-[10px] px-1.5 py-0.5 rounded font-mono" style={KBD_STYLE}>
                {modShortcutLabel('k')}
              </kbd>
            )}
          </button>

          {/* Search */}
          <div className="px-3 mb-2">
            <div
              className="focus-ring-within flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm"
              style={{ background: 'var(--color-bg-secondary)', border: '1px solid var(--color-border)' }}
            >
              <Search size={14} aria-hidden="true" style={{ color: 'var(--color-text-tertiary)' }} />
              <input
                type="search"
                placeholder="Search chats..."
                aria-label="Search chats"
                aria-keyshortcuts={singleKeys ? '/' : undefined}
                {...{ [CHAT_SEARCH_ATTR]: '' }}
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onKeyDown={(e) => {
                  // Down from the search box goes on to the chats it found.
                  if (e.key !== 'ArrowDown') return;
                  const first = document.querySelector<HTMLElement>('[data-conversation]');
                  if (first) {
                    e.preventDefault();
                    first.focus();
                  }
                }}
                className="flex-1 bg-transparent outline-none text-sm"
                style={{ color: 'var(--color-text)' }}
              />
            </div>
          </div>

          {/* Conversation list */}
          <div className="flex-1 overflow-y-auto px-2">
            <ConversationList searchQuery={searchQuery} />
          </div>

          {/* Bottom nav */}
          <nav aria-label="Pages" className="px-2 pb-3 pt-2 flex flex-col gap-0.5" style={{ borderTop: '1px solid var(--color-border)' }}>
            {EVERYDAY_PAGES.map(pageLink)}
            <button
              type="button"
              onClick={() => togglePart('morePagesOpen')}
              aria-expanded={moreOpen}
              aria-controls="more-pages"
              className="flex items-center gap-3 px-3 py-1.5 rounded-lg text-sm transition-colors w-full text-left cursor-pointer hover:bg-[var(--color-bg-secondary)]"
              style={{ color: 'var(--color-text-secondary)' }}
            >
              <ChevronRight size={16} aria-hidden="true" className={`transition-transform ${moreOpen ? 'rotate-90' : ''}`} />
              More pages
            </button>
            <div id="more-pages" className="flex flex-col gap-0.5">{morePages.map(pageLink)}</div>
          </nav>
        </div>
      </aside>
    </>
  );
}

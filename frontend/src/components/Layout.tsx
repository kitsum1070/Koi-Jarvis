import { useEffect, useRef, useState } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router';
import { ApprovalBell } from './ApprovalBell';
import { Sidebar } from './Sidebar/Sidebar';
import { SystemPulse } from './SystemPulse';
import { useAppStore } from '../lib/store';
import { checkHealth } from '../lib/api';
import { usePageShortcuts } from '../hooks/usePageShortcuts';
import { useNewChat } from '../hooks/useNewChat';
import { focusPageStart, MAIN_ID, mainRegion } from '../lib/keyboard-nav';
import { pageTitle } from '../lib/shortcuts';
import { KeyboardShortcutsDialog } from './KeyboardShortcutsDialog';

export function Layout() {
  const sidebarOpen = useAppStore((s) => s.sidebarOpen);
  const [apiReachable, setApiReachable] = useState<boolean | null>(null);
  const shortcutHelpOpen = useAppStore((s) => s.shortcutHelpOpen);
  const newChat = useNewChat();
  usePageShortcuts(newChat);

  // A route change in a single-page app moves nothing by itself: name the
  // browser tab after the page and, unless the new page already took the
  // keyboard (the chat box does), start the keyboard at the page's heading.
  const { pathname } = useLocation();
  const shownPath = useRef(pathname);
  useEffect(() => {
    document.title = pageTitle(pathname);
    if (shownPath.current === pathname) return;
    shownPath.current = pathname;
    const main = mainRegion();
    const active = document.activeElement;
    if (main && active && active !== main && main.contains(active)) return;
    focusPageStart(main);
  }, [pathname]);

  useEffect(() => {
    const check = () => checkHealth().then(setApiReachable);
    check();
    const interval = setInterval(check, 30000);
    const onFocus = () => check();
    window.addEventListener('focus', onFocus);
    return () => {
      clearInterval(interval);
      window.removeEventListener('focus', onFocus);
    };
  }, []);

  const navigate = useNavigate();

  return (
    <div className="flex flex-col h-full w-full overflow-hidden relative" style={{ paddingTop: '3px' }}>
      <a
        href={`#${MAIN_ID}`}
        className="skip-link"
        onClick={(e) => {
          e.preventDefault();
          focusPageStart(mainRegion());
        }}
      >
        Skip to content
      </a>
      <div className="hud-backdrop" aria-hidden="true" />
      <SystemPulse apiReachable={apiReachable} />
      <ApprovalBell />

      {/* Health check banner */}
      {apiReachable === false && (
        <div
          className="flex items-center gap-3 px-4 py-2 text-sm shrink-0"
          style={{
            background: 'color-mix(in srgb, var(--color-error) 8%, transparent)',
            borderBottom: '1px solid color-mix(in srgb, var(--color-error) 15%, transparent)',
            color: 'var(--color-text)',
          }}
        >
          <span
            className="w-1.5 h-1.5 rounded-full shrink-0"
            style={{ background: 'var(--color-error)' }}
          />
          <span>Cannot reach the Jarvis server</span>
          <button
            onClick={() => navigate('/settings')}
            className="text-sm underline cursor-pointer ml-auto shrink-0"
            style={{ color: 'var(--color-accent)' }}
          >
            Change URL
          </button>
        </div>
      )}

      <div className="flex flex-1 min-h-0 relative z-10">
        <Sidebar />
        {sidebarOpen && (
          <div
            className="fixed inset-0 z-20 bg-black/40 md:hidden"
            onClick={() => useAppStore.getState().setSidebarOpen(false)}
          />
        )}
        <main
          id={MAIN_ID}
          tabIndex={-1}
          className="flex-1 flex flex-col min-w-0 h-full relative overflow-hidden"
          style={{ background: 'transparent' }}
        >
          <div className="flex-1 flex flex-col min-w-0 min-h-0 relative z-[2]">
            <Outlet />
          </div>
        </main>
      </div>
      {shortcutHelpOpen && <KeyboardShortcutsDialog />}
    </div>
  );
}

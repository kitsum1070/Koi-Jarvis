import { useEffect, useRef, useState } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router';
import { ApprovalBell } from './ApprovalBell';
import { Sidebar } from './Sidebar/Sidebar';
import { SystemPulse } from './SystemPulse';
import { useAppStore } from '../lib/store';
import { checkServerStatus, type ServerStatus } from '../lib/server-status';
import { usePageShortcuts } from '../hooks/usePageShortcuts';
import { useNewChat } from '../hooks/useNewChat';
import { focusPageStart, MAIN_ID, mainRegion } from '../lib/keyboard-nav';
import { pageTitle } from '../lib/shortcuts';
import { KeyboardShortcutsDialog } from './KeyboardShortcutsDialog';

export function Layout() {
  const sidebarOpen = useAppStore((s) => s.sidebarOpen);
  const apiUrl = useAppStore((s) => s.settings.apiUrl);
  const [status, setStatus] = useState<ServerStatus | null>(null);
  const apiReachable = status ? status.reachability === 'reachable' : null;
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
    if (window.matchMedia?.('(max-width: 767px)').matches) {
      useAppStore.getState().setSidebarOpen(false);
    }
    const main = mainRegion();
    const active = document.activeElement;
    if (main && active && active !== main && main.contains(active)) return;
    focusPageStart(main);
  }, [pathname]);

  useEffect(() => {
    let active = true;
    const check = () => checkServerStatus().then((result) => { if (active) setStatus(result); });
    check();
    const interval = setInterval(check, 30000);
    const onFocus = () => check();
    window.addEventListener('focus', onFocus);
    return () => {
      active = false;
      clearInterval(interval);
      window.removeEventListener('focus', onFocus);
    };
  }, [apiUrl]);

  const navigate = useNavigate();

  useEffect(() => {
    const narrow = window.matchMedia('(max-width: 767px)');
    const onChange = () => {
      if (narrow.matches) useAppStore.getState().setSidebarOpen(false);
    };
    narrow.addEventListener('change', onChange);
    return () => narrow.removeEventListener('change', onChange);
  }, []);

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

      {/* Health check banner */}
      {status && (status.reachability === 'unreachable' || status.engine !== 'healthy') && (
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
          <span role="status">{status.reachability === 'unreachable' ? 'Cannot reach the Jarvis server' : status.engine === 'unhealthy' ? 'Jarvis reports that its engine is not ready' : 'Jarvis engine status is unknown'} · {status.target}</span>
          <button onClick={() => { void checkServerStatus().then(setStatus); }} className="text-sm underline cursor-pointer ml-auto shrink-0">Retry</button>
          <button
            onClick={() => navigate('/settings?section=advanced')}
            className="text-sm underline cursor-pointer shrink-0"
            style={{ color: 'var(--color-text)' }}
          >
            Settings
          </button>
        </div>
      )}

      <div className="flex flex-1 min-h-0 relative z-10">
        <ApprovalBell />
        <Sidebar />
        {sidebarOpen && (
          <div
            className="fixed inset-0 z-20 bg-black/40 md:hidden"
            onClick={() => {
              useAppStore.getState().setSidebarOpen(false);
              requestAnimationFrame(() => document.querySelector<HTMLButtonElement>('[aria-label="Show sidebar"]')?.focus());
            }}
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

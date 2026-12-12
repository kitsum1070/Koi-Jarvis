import { useEffect } from 'react';
import { useNavigate } from 'react-router';
import { useAppStore } from '../lib/store';
import {
  createShortcutHandler,
  deepActiveElement,
  hasOpenDialog,
  type ShortcutAction,
} from '../lib/shortcuts';
import {
  focusChatSearch,
  focusPageSearch,
  focusPageStart,
  mainRegion,
  moveListItem,
} from '../lib/keyboard-nav';
import { requestTranslate } from '../lib/translate';

/** Listens on the window for the single-key shortcuts. */
export function usePageShortcuts(onNewChat: () => void): void {
  const navigate = useNavigate();

  useEffect(() => {
    const runAction = (action: ShortcutAction): boolean => {
      const store = useAppStore.getState();
      switch (action) {
        case 'help':
          store.setShortcutHelpOpen(true);
          return true;
        case 'new-chat':
          onNewChat();
          return true;
        case 'search':
          if (focusPageSearch(mainRegion()) || focusChatSearch(document)) return true;
          if (store.sidebarOpen) return false;
          // The chat search lives in the sidebar; open it first.
          store.setSidebarOpen(true);
          requestAnimationFrame(() => focusChatSearch(document));
          return true;
        case 'next-item':
          return moveListItem(mainRegion(), 1, deepActiveElement(document));
        case 'previous-item':
          return moveListItem(mainRegion(), -1, deepActiveElement(document));
        case 'translate':
          return requestTranslate();
      }
    };

    const handleKeyDown = createShortcutHandler({
      navigate: (path) => navigate(path),
      // navigate() updates the address straight away but React renders the
      // new location later, so a quick second key press must read it here.
      getPathname: () => window.location.pathname,
      isOverlayOpen: () => {
        const { commandPaletteOpen, optInModalOpen, shortcutHelpOpen } = useAppStore.getState();
        return commandPaletteOpen || optInModalOpen || shortcutHelpOpen || hasOpenDialog(document);
      },
      getActiveElement: () => deepActiveElement(document),
      isEnabled: () => useAppStore.getState().settings.pageShortcutsEnabled !== false,
      focusPage: () => focusPageStart(mainRegion()),
      runAction,
    });
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [navigate, onNewChat]);
}

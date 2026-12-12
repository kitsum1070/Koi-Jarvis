import { useCallback } from 'react';
import { useNavigate } from 'react-router';
import { useAppStore } from '../lib/store';
import { focusPageStart, mainRegion } from '../lib/keyboard-nav';

/**
 * Opens a new chat with the keyboard in its message box. An empty chat is
 * reused instead of piling up blank ones.
 */
export function useNewChat(): () => void {
  const navigate = useNavigate();
  return useCallback(() => {
    const { messages, selectedModel, createConversation } = useAppStore.getState();
    if (messages.length > 0) createConversation(selectedModel);
    navigate('/');
    // On another page the chat mounts and takes the keyboard itself; on the
    // chat page nothing remounts, so hand it over once the new chat renders.
    requestAnimationFrame(() => focusPageStart(mainRegion()));
  }, [navigate]);
}

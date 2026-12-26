import { Trash2 } from 'lucide-react';
import { useNavigate } from 'react-router';
import { useState } from 'react';
import { toast } from 'sonner';
import { CHATS_NOTE, olderTracesNote, retryChats } from '../../lib/chats';
import { useAppStore } from '../../lib/store';
import { useChatRequestRunning } from '../../lib/chat-request';
import { ChatChangeDialog } from '../Chat/ChatChangeDialog';
import { handleListArrows } from '../../lib/keyboard-nav';

interface Props {
  searchQuery: string;
}

export function formatRelativeTime(timestamp: number): string {
  const diff = Date.now() - timestamp;
  const minutes = Math.floor(diff / 60000);
  if (minutes < 1) return 'Just now';
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 7) return `${days}d ago`;
  return new Date(timestamp).toLocaleDateString();
}

export function ConversationList({ searchQuery }: Props) {
  const navigate = useNavigate();
  const conversations = useAppStore((s) => s.conversations);
  const activeId = useAppStore((s) => s.activeId);
  const chatsStatus = useAppStore((s) => s.chatsStatus);
  const chatsProblem = useAppStore((s) => s.chatsProblem);
  const streamingConversationId = useAppStore((s) =>
    s.streamState.isStreaming ? s.streamState.conversationId : null,
  );
  const selectConversation = useAppStore((s) => s.selectConversation);
  const deleteConversation = useAppStore((s) => s.deleteConversation);
  const requestRunning = useChatRequestRunning();
  const [pendingDelete, setPendingDelete] = useState<{ id: string; title: string } | null>(null);

  const filtered = searchQuery
    ? conversations.filter((c) =>
        c.title.toLowerCase().includes(searchQuery.toLowerCase()),
      )
    : conversations;

  if (filtered.length === 0) {
    return (
      <div className="px-3 py-8 text-center text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
        <p>{searchQuery && conversations.length ? 'No matching chats' : CHATS_NOTE[chatsStatus]} {chatsStatus === 'unavailable' && chatsProblem}</p>
        {chatsStatus === 'unavailable' && <button type="button" onClick={retryChats} className="mt-2 underline cursor-pointer">Try again</button>}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-0.5 py-1" aria-busy={chatsStatus === 'moving'} onKeyDown={(e) => handleListArrows(e, '[data-conversation]')}>
      {pendingDelete && <ChatChangeDialog title="Delete this chat?" confirmLabel="Delete chat"
        description={'“' + pendingDelete.title + '” will be deleted, and its requests and replies leave the traces under Insights. Backups made before still have it until those are deleted.'
          + olderTracesNote(conversations.find((chat) => chat.id === pendingDelete.id)?.createdAt ?? 0)}
        onCancel={() => setPendingDelete(null)} onConfirm={() => {
          setPendingDelete(null);
          void deleteConversation(pendingDelete.id).then((deleted) => {
            if (!deleted) toast.error('This chat was not deleted, because Jarvis did not confirm it. Try again.');
          });
        }} />}
      {filtered.map((conv) => {
        const isActive = conv.id === activeId;
        const isStreaming = conv.id === streamingConversationId;
        return (
          <div
            key={conv.id}
            className="group flex items-center rounded-lg cursor-pointer transition-colors"
            style={{
              background: isActive ? 'var(--color-bg-tertiary)' : 'transparent',
            }}
            onMouseEnter={(e) => {
              if (!isActive) e.currentTarget.style.background = 'var(--color-bg-secondary)';
            }}
            onMouseLeave={(e) => {
              if (!isActive) e.currentTarget.style.background = 'transparent';
            }}
          >
            <button
              data-conversation=""
              aria-current={isActive ? 'true' : undefined}
              onClick={() => {
                selectConversation(conv.id);
                if (window.matchMedia?.('(max-width: 767px)').matches) useAppStore.getState().setSidebarOpen(false);
                navigate('/');
              }}
              className="flex-1 text-left px-3 py-2 min-w-0 cursor-pointer"
            >
              <div
                className="text-sm truncate"
                style={{
                  color: isActive ? 'var(--color-text)' : 'var(--color-text-secondary)',
                  fontWeight: isActive ? 500 : 400,
                }}
              >
                {conv.title}
              </div>
              <div className="text-[11px] mt-0.5" style={{ color: 'var(--color-text-tertiary)' }}>
                {formatRelativeTime(conv.updatedAt)}
              </div>
            </button>
            <button
              onClick={(e) => {
                e.stopPropagation();
                setPendingDelete({ id: conv.id, title: conv.title });
              }}
              disabled={isStreaming || requestRunning}
              aria-label={`Delete ${conv.title}`}
              className="p-1.5 mr-1 rounded opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 focus-visible:opacity-100 transition-opacity cursor-pointer disabled:cursor-not-allowed disabled:opacity-30"
              style={{ color: 'var(--color-text-tertiary)' }}
              onMouseEnter={(e) => {
                if (!isStreaming) e.currentTarget.style.color = 'var(--color-error)';
              }}
              onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--color-text-tertiary)')}
              title={
                isStreaming
                  ? 'Stop generating before deleting this conversation'
                  : 'Delete conversation'
              }
            >
              <Trash2 size={14} />
            </button>
          </div>
        );
      })}
    </div>
  );
}

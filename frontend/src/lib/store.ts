import { create } from 'zustand';
import type {
  ConversationStore,
  ChatMessage,
  LiveEnergyMetrics,
  LogEntry,
  ModelInfo,
  MessageTelemetry,
  ResearchSearchTrace,
  ResearchSource,
  SavingsData,
  ServerInfo,
  StreamState,
  ToolCallInfo,
  TokenUsage,
} from '../types';
import type { ManagedAgent } from './api';
import { isEmbedOnlyModel } from './model-capabilities';
import { DEFAULT_TRANSLATE_TARGET } from './translate';
import { chatRequestRunning } from './chat-request';
import { REPLY_TOKENS_MAX } from './chat-reply';
import {
  addChatMessage, changeReply, connectChats, createChat, removeChat, replaceChats, saveNow, selectChat, type ChatsView,
} from './chats';

export interface CachedConnector {
  connector_id: string;
  display_name: string;
  connected: boolean;
  chunks: number;
  auth_type: string;
  available: boolean;
}

export interface AgentEvent {
  type: string;
  timestamp: number;
  data: Record<string, unknown>;
}

// ── Settings, kept in localStorage ────────────────────────────────────

const SETTINGS_KEY = 'openjarvis-settings';

function generateId(): string {
  return Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
}

export type ThemeMode = 'light' | 'dark' | 'system';

interface Settings {
  theme: ThemeMode;
  apiUrl: string;
  // Local server API key (OPENJARVIS_API_KEY). Sent as a Bearer token on
  // /v1 + /api requests so a key-protected `jarvis serve` doesn't 401 the
  // frontend (#266). Empty = no auth header (keyless local default).
  apiKey: string;
  fontSize: 'small' | 'default' | 'large';
  includeMemoryContext: boolean;
  readinessDismissed: boolean;
  defaultModel: string;
  defaultAgent: string;
  // Reply tuning for Chat. null leaves the value to the server's settings.
  temperature: number | null;
  maxTokens: number | null;
  speechEnabled: boolean;
  voiceOutputEnabled: boolean;
  voiceAutoplay: boolean;
  // Single-key page shortcuts such as H and C (lib/shortcuts.ts).
  pageShortcutsEnabled: boolean;
  // Word translation (lib/translate.ts): language, double-click and the selection button.
  translateLanguage: string;
  translateOnDoubleClick: boolean;
  translateSelectionButton: boolean;
  // Parts of the page that stay as they were left.
  systemPanelOpen: boolean;
  morePagesOpen: boolean;
  // Which meaning the saved values have (see upgradeSettings).
  version: 2;
}

/**
 * Settings saved without a version held a number for both reply settings even
 * if nobody had chosen one, so the old starting values count as not chosen.
 */
function upgradeSettings(saved: Partial<Settings>): Partial<Settings> {
  const maxTokens = saved.maxTokens == null ? null : Math.min(saved.maxTokens, REPLY_TOKENS_MAX);
  if (saved.version === 2) return { ...saved, maxTokens };
  return {
    ...saved,
    version: 2,
    temperature: saved.temperature === 0.7 ? null : saved.temperature ?? null,
    maxTokens: maxTokens === 4096 ? null : maxTokens,
  };
}

function loadSettings(): Settings {
  const defaults: Settings = {
    theme: 'system',
    apiUrl: '',
    apiKey: '',
    fontSize: 'default',
    includeMemoryContext: true,
    readinessDismissed: false,
    defaultModel: '',
    defaultAgent: '',
    temperature: null,
    maxTokens: null,
    speechEnabled: false,
    voiceOutputEnabled: false,
    voiceAutoplay: false,
    pageShortcutsEnabled: true,
    translateLanguage: DEFAULT_TRANSLATE_TARGET,
    translateOnDoubleClick: true,
    translateSelectionButton: true,
    systemPanelOpen: false,
    morePagesOpen: false,
    version: 2,
  };
  try {
    const raw = localStorage.getItem(SETTINGS_KEY);
    if (!raw) return defaults;
    return { ...defaults, ...upgradeSettings(JSON.parse(raw)) };
  } catch {
    return defaults;
  }
}

function saveSettings(settings: Settings): void {
  localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
}

// ── Store ─────────────────────────────────────────────────────────────

const INITIAL_STREAM: StreamState = {
  conversationId: null,
  messageId: null,
  isStreaming: false,
  phase: '',
  elapsedMs: 0,
  activeToolCalls: [],
  content: '',
};

function initialModel(models: ModelInfo[], preferred: string, server: ServerInfo | null): string {
  const chatModels = models.filter((model) => !isEmbedOnlyModel(model.id));
  return [preferred, server?.model, chatModels[0]?.id].find(
    (id) => !!id && chatModels.some((model) => model.id === id),
  ) ?? '';
}

interface AppState extends ChatsView {
  // Conversations: see lib/chats.ts
  streamState: StreamState;

  // Models & server
  models: ModelInfo[];
  modelsLoading: boolean;
  selectedModel: string;
  selectedModelExplicit: boolean;
  serverInfo: ServerInfo | null;
  savings: SavingsData | null;

  // Settings
  settings: Settings;

  // Command palette
  commandPaletteOpen: boolean;

  // Keyboard shortcuts dialog
  shortcutHelpOpen: boolean;

  // Sidebar
  sidebarOpen: boolean;

  // Actions: conversations
  /** Rejects if Jarvis did not accept the chats; then nothing was changed. */
  replaceConversations: (store: ConversationStore) => Promise<void>;
  createConversation: (model?: string) => string;
  selectConversation: (id: string) => void;
  /** False if Jarvis did not confirm it; then the chat is still there. */
  deleteConversation: (id: string) => Promise<boolean>;
  /** False if the chat is not loaded or was deleted. */
  addMessage: (conversationId: string, message: ChatMessage) => boolean;
  updateReply: (
    conversationId: string,
    messageId: string,
    content: string,
    toolCalls?: ToolCallInfo[],
    usage?: TokenUsage,
    telemetry?: MessageTelemetry,
    audio?: { url: string },
    researchTraces?: ResearchSearchTrace[],
    researchSources?: ResearchSource[],
    /** Null when the reply has finished. */
    outcome?: ChatMessage['outcome'] | null,
  ) => void;
  setStreamState: (state: Partial<StreamState>) => void;
  resetStream: () => void;

  // Deep Research toggle
  deepResearch: boolean;
  setDeepResearch: (on: boolean) => void;

  // Actions: models & server
  setModels: (models: ModelInfo[]) => void;
  setModelsLoading: (loading: boolean) => void;
  setSelectedModel: (model: string) => void;
  setServerInfo: (info: ServerInfo | null) => void;
  setSavings: (data: SavingsData | null) => void;
  incrementSavings: (usage: TokenUsage) => void;

  // Live GPU metrics — streamed from /api/research system_metrics events.
  // When non-null, the System panel renders this instead of polled values
  // so Power (W) and Energy (kJ) update in real time during a research run.
  liveEnergy: LiveEnergyMetrics | null;
  setLiveEnergy: (data: LiveEnergyMetrics | null) => void;

  // Actions: settings
  updateSettings: (partial: Partial<Settings>) => void;

  // Actions: UI
  setCommandPaletteOpen: (open: boolean) => void;
  setShortcutHelpOpen: (open: boolean) => void;
  toggleSidebar: () => void;
  setSidebarOpen: (open: boolean) => void;
  /** Opens or closes a part of the page and remembers it. */
  togglePart: (part: 'systemPanelOpen' | 'morePagesOpen') => void;

  // Data sources (cached between visits to avoid empty-state flicker)
  cachedConnectors: CachedConnector[] | null;
  setCachedConnectors: (list: CachedConnector[] | null) => void;

  // Agents
  managedAgents: ManagedAgent[];
  managedAgentsLoading: boolean;
  selectedAgentId: string | null;

  // Actions: agents
  setManagedAgents: (agents: ManagedAgent[]) => void;
  setManagedAgentsLoading: (loading: boolean) => void;
  setSelectedAgentId: (id: string | null) => void;

  // Agent events (live stream)
  agentEvents: AgentEvent[];
  addAgentEvent: (event: AgentEvent) => void;
  clearAgentEvents: () => void;

  // Logs
  logEntries: LogEntry[];
  addLogEntry: (entry: LogEntry) => void;
  clearLogs: () => void;

  // Model loading
  modelLoading: boolean;
  setModelLoading: (loading: boolean) => void;
}

export const useAppStore = create<AppState>((set, get) => {
  return {
    ...connectChats((view) => set(view)),
    streamState: INITIAL_STREAM,

    models: [],
    modelsLoading: true,
    selectedModel: '',
    selectedModelExplicit: false,
    serverInfo: null,
    savings: null,

    settings: loadSettings(),

    commandPaletteOpen: false,
    shortcutHelpOpen: false,
    sidebarOpen: typeof window === 'undefined' || !window.matchMedia || window.matchMedia('(min-width: 768px)').matches,

    // ── Conversations ───────────────────────────────────────────────

    replaceConversations: async (store) => {
      if (chatRequestRunning()) throw new Error('Wait for the current reply to finish before replacing chats.');
      await replaceChats(store);
    },

    createConversation: (model) => {
      const id = generateId();
      createChat(id, model || get().selectedModel || 'default');
      return id;
    },

    selectConversation: selectChat,

    deleteConversation: async (id) => {
      const { isStreaming, conversationId } = get().streamState;
      if (chatRequestRunning() || (isStreaming && conversationId === id)) return true;
      return removeChat(id);
    },

    addMessage: addChatMessage,

    updateReply: (
      conversationId, messageId, content, toolCalls, usage, telemetry, audio, researchTraces, researchSources, outcome,
    ) => {
      // Only what is given replaces what the message had.
      changeReply(conversationId, messageId, {
        content,
        ...(toolCalls && { toolCalls }),
        ...(usage && { usage }),
        ...(telemetry && { telemetry }),
        ...(audio && { audio }),
        ...(researchTraces && { researchTraces }),
        ...(researchSources && { researchSources }),
        ...(outcome !== undefined && { outcome: outcome ?? undefined }),
      });
    },

    setStreamState: (partial: Partial<StreamState>) => {
      set((s) => ({ streamState: { ...s.streamState, ...partial } }));
    },

    resetStream: () => {
      set({ streamState: INITIAL_STREAM });
      saveNow();
    },

    // ── Deep Research ─────────────────────────────────────────────
    deepResearch: false,
    setDeepResearch: (on: boolean) => set({ deepResearch: on }),

    // ── Models & server ────────────────────────────────────────────

    setModels: (models: ModelInfo[]) =>
      set((state) => {
        return {
          models,
          selectedModel: state.selectedModelExplicit
            ? state.selectedModel
            : initialModel(models, state.settings.defaultModel, state.serverInfo),
        };
      }),
    setModelsLoading: (loading: boolean) => set({ modelsLoading: loading }),
    setSelectedModel: (model: string) => set((state) => ({
      selectedModel: model,
      selectedModelExplicit: state.models.some((item) => item.id === model && !isEmbedOnlyModel(item.id)),
    })),
    setServerInfo: (info: ServerInfo | null) => set((state) => ({
      serverInfo: info,
      selectedModel: state.selectedModelExplicit ? state.selectedModel : initialModel(state.models, state.settings.defaultModel, info),
    })),
    setSavings: (data: SavingsData | null) => set({ savings: data }),
    incrementSavings: (usage: TokenUsage) => {
      const cur = get().savings;
      const prompt = usage.prompt_tokens ?? 0;
      const completion = usage.completion_tokens ?? 0;
      const total = usage.total_tokens ?? prompt + completion;
      set({
        savings: {
          total_calls: (cur?.total_calls ?? 0) + 1,
          total_prompt_tokens: (cur?.total_prompt_tokens ?? 0) + prompt,
          total_completion_tokens: (cur?.total_completion_tokens ?? 0) + completion,
          total_tokens: (cur?.total_tokens ?? 0) + total,
          local_cost: cur?.local_cost ?? 0,
          per_provider: cur?.per_provider ?? [],
          token_counting_version: cur?.token_counting_version,
        },
      });
    },

    liveEnergy: null,
    setLiveEnergy: (data: LiveEnergyMetrics | null) => set({ liveEnergy: data }),

    cachedConnectors: null,
    setCachedConnectors: (list) => set({ cachedConnectors: list }),

    // ── Settings ───────────────────────────────────────────────────

    updateSettings: (partial: Partial<Settings>) => {
      const updated = { ...get().settings, ...partial };
      saveSettings(updated);
      set({ settings: updated });
    },

    // ── UI ──────────────────────────────────────────────────────────

    setCommandPaletteOpen: (open: boolean) => set({ commandPaletteOpen: open }),
    setShortcutHelpOpen: (open: boolean) => set({ shortcutHelpOpen: open }),
    toggleSidebar: () => set((s) => ({ sidebarOpen: !s.sidebarOpen })),
    setSidebarOpen: (open: boolean) => set({ sidebarOpen: open }),
    togglePart: (part) => {
      const settings = { ...get().settings, [part]: !get().settings[part] };
      set({ settings });
      try {
        saveSettings(settings);
      } catch {
        // Browser storage is full: it still opens, until the page is loaded again.
      }
    },

    // ── Agents ─────────────────────────────────────────────────────

    managedAgents: [],
    managedAgentsLoading: false,
    selectedAgentId: null,

    setManagedAgents: (agents) => set({ managedAgents: agents }),
    setManagedAgentsLoading: (loading) => set({ managedAgentsLoading: loading }),
    setSelectedAgentId: (id) => set({ selectedAgentId: id }),

    agentEvents: [],
    addAgentEvent: (event) => set((s) => ({
      agentEvents: [...s.agentEvents.slice(-99), event],
    })),
    clearAgentEvents: () => set({ agentEvents: [] }),

    // ── Logs ────────────────────────────────────────────────────────
    logEntries: [],
    addLogEntry: (entry) => set((s) => ({
      logEntries: [...s.logEntries.slice(-499), entry],
    })),
    clearLogs: () => set({ logEntries: [] }),

    // ── Model loading ───────────────────────────────────────────────
    modelLoading: false,
    setModelLoading: (loading) => set({ modelLoading: loading }),
  };
});

export { generateId };

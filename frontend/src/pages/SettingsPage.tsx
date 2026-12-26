import {
  useState,
  useEffect,
  useCallback,
  useRef,
  useId,
  useContext,
  useLayoutEffect,
  useMemo,
  createContext,
  cloneElement,
  isValidElement,
} from 'react';
import { MemoryRouter, useInRouterContext, useSearchParams } from 'react-router';
import { checkServerStatus, type ServerStatus } from '../lib/server-status';
import {
  Palette,
  Globe,
  Cpu,
  Database,
  Info,
  Check,
  Sun,
  Moon,
  Monitor,
  Download,
  Upload,
  Trash2,
  Mic,
  Key,
  Search,
  Brain,
  Languages,
  Plug,
  CircleHelp,
  ChevronDown,
  Wrench,
  BookMarked,
} from 'lucide-react';
import { isEmbedOnlyModel } from '../lib/model-capabilities';
import { useAppStore, type ThemeMode } from '../lib/store';
import { DEFAULT_TRANSLATE_TARGET, TRANSLATE_LANGUAGES } from '../lib/translate';
import { emptyConversationStore, exportChats, parseConversationFile } from '../lib/conversation-files';
import { useChatRequestRunning } from '../lib/chat-request';
import { REPLY_TOKENS_MAX } from '../lib/chat-reply';
import { Backups } from '../components/Settings/Backups';
import { OldChats } from '../components/Settings/OldChats';
import { CHATS_NOTE, olderTracesNote } from '../lib/chats';
import { SettingRowContext, Switch } from '../components/Settings/Switch';
import { RestartButton } from '../components/Settings/Restart';
import { ToolChoices } from '../components/Settings/ToolChoices';
import { MorningSummarySettings } from '../components/Settings/MorningSummary';
import { MemoryList } from '../components/Settings/Memories';
import { countMemories, fetchMemories, plural, type Memories } from '../lib/memories';
import { ChatChangeDialog } from '../components/Chat/ChatChangeDialog';
import type { ConversationStore } from '../types';
import './settings-page.css';
import {
  fetchModels,
  fetchSpeechHealth,
  fetchTtsHealth,
  fetchToolCredentialStatus,
  saveToolCredentials,
  deleteToolCredential,
} from '../lib/api';

const CREDENTIAL_STATUS_CHANGED = 'openjarvis-credential-status-changed';

function OllamaModelList() {
  const [models, setModels] = useState<string[]>([]);
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const [attempt, setAttempt] = useState(0);
  const active = useContext(SettingsGroupContext) === 'assistant';
  const apiUrl = useAppStore((s) => s.settings.apiUrl);
  useEffect(() => {
    if (!active) return;
    let current = true;
    setStatus('loading');
    fetchModels()
      .then(list => {
        if (current) {
          setModels(list.filter(m => m.owned_by !== 'litellm').map(m => m.id));
          setStatus('ready');
        }
      })
      .catch(() => { if (current) setStatus('error'); });
    return () => { current = false; };
  }, [active, apiUrl, attempt]);
  if (status === 'loading') return <span className="text-xs text-[var(--color-text-secondary)]">Checking…</span>;
  if (status === 'error') return <div className="flex items-center gap-2 text-xs text-[var(--color-text-secondary)]">
    <span>Could not load models</span><button type="button" className="underline text-[var(--color-accent)] cursor-pointer" onClick={() => setAttempt((n) => n + 1)}>Retry</button>
  </div>;
  if (models.length === 0) return <span className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>No models found</span>;
  return (
    <div className="flex flex-wrap gap-1">
      {models.map(name => (
        <span key={name} className="px-2 py-0.5 rounded-md text-xs"
          style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text-secondary)' }}>
          {name}
        </span>
      ))}
    </div>
  );
}

function ApiKeyInput({
  keyName,
  placeholder,
  toolName,
}: {
  keyName: string;
  placeholder: string;
  toolName: string;
}) {
  const [value, setValue] = useState('');
  const [saved, setSaved] = useState(false);
  const [hasKey, setHasKey] = useState(false);
  const [error, setError] = useState('');
  const active = useContext(SettingsGroupContext) === 'features';

  const refresh = useCallback(async () => {
    try {
      const status = await fetchToolCredentialStatus(toolName);
      setHasKey(!!status[keyName]);
    } catch {
      setHasKey(false);
    }
  }, [keyName, toolName]);

  useEffect(() => {
    if (!active) return;
    void refresh();
    window.addEventListener(CREDENTIAL_STATUS_CHANGED, refresh);
    return () => window.removeEventListener(CREDENTIAL_STATUS_CHANGED, refresh);
  }, [active, refresh]);

  const save = async (v: string) => {
    const next = v.trim();
    if (!next) return;
    setError('');
    try {
      await saveToolCredentials(toolName, { [keyName]: next });
      setValue('');
      setHasKey(true);
      setSaved(true);
      window.dispatchEvent(new Event(CREDENTIAL_STATUS_CHANGED));
      setTimeout(() => setSaved(false), 2000);
    } catch (e: any) {
      setError(e?.message || 'Failed to save API key');
    }
  };

  const remove = async () => {
    setError('');
    try {
      await deleteToolCredential(toolName, keyName);
      setValue('');
      setHasKey(false);
      setSaved(true);
      window.dispatchEvent(new Event(CREDENTIAL_STATUS_CHANGED));
      setTimeout(() => setSaved(false), 2000);
    } catch (e: any) {
      setError(e?.message || 'Failed to remove API key');
    }
  };

  const row = useContext(SettingRowContext);
  const claimLabel = row?.claimLabel;
  useLayoutEffect(() => claimLabel?.(), [claimLabel]);

  return (
    <div className="flex items-center gap-2">
      <input
        type="password"
        id={row?.controlId}
        aria-describedby={row?.descriptionId}
        value={value}
        onChange={e => setValue(e.target.value)}
        onBlur={() => { if (value.trim()) void save(value); }}
        placeholder={hasKey ? 'Saved by local server' : placeholder}
        className="jarvis-field w-56" />
      {hasKey && (
        <button
          onClick={() => void remove()}
          className="jarvis-button danger"
        >
          Remove
        </button>
      )}
      {saved && <span className="text-xs" style={{ color: 'var(--color-success)' }}>Saved</span>}
      {error && <span className="text-xs" style={{ color: 'var(--color-error)' }}>{error}</span>}
    </div>
  );
}

const SETTINGS_GROUPS = [
  { id: 'assistant', label: 'Assistant', icon: Brain },
  { id: 'appearance', label: 'Appearance', icon: Palette },
  { id: 'voice', label: 'Voice and language', icon: Languages },
  { id: 'tools', label: 'What Jarvis can use', icon: Wrench },
  { id: 'memories', label: 'What Jarvis remembers', icon: BookMarked },
  { id: 'features', label: 'Connections and tools', icon: Plug },
  { id: 'data', label: 'Data', icon: Database },
  { id: 'about', label: 'About', icon: CircleHelp },
] as const;
type SettingsGroup = typeof SETTINGS_GROUPS[number]['id'];
const groupForSection: Record<string, SettingsGroup> = {
  Models: 'assistant', Memory: 'assistant', 'Reply tuning': 'assistant', Display: 'appearance', Keyboard: 'appearance',
  Translation: 'voice', Speech: 'voice', Tools: 'features', Connection: 'features',
  Chats: 'data', 'Koi-Jarvis': 'about',
};
/** Sections kept by the Jarvis server; everything else belongs to this browser. */
const SERVER_SECTIONS = new Set(['Tools']);
const SettingsGroupContext = createContext<SettingsGroup>('assistant');
const SavedSettingContext = createContext<string | null>(null);
const FailedSettingContext = createContext<string | null>(null);

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  const group = useContext(SettingsGroupContext);
  return (
    <div hidden={groupForSection[title] !== group} className="jarvis-settings-section">
      <section className="jarvis-settings-card" aria-label={title}>
        <div className="jarvis-settings-card-head">
          <h3>{title}</h3>
          {SERVER_SECTIONS.has(title) && <span>Saved on the Jarvis server</span>}
        </div>
        {children}
      </section>
    </div>
  );
}

export function PageShortcutsSwitch({ enabled, onToggle }: { enabled: boolean; onToggle: () => void }) {
  return <Switch checked={enabled} onToggle={onToggle} label="Single-key shortcuts" />;
}

const FORM_TAGS = new Set(['input', 'select', 'textarea']);

/**
 * A labelled setting. A form field placed straight inside is named by the
 * label and described by the description; a group of controls (such as the
 * theme buttons) is named as a group. Switch and key inputs read the ids
 * from context.
 */
/** The value of a reply setting, with a way back to the default once it was changed. */
function ReplySetting({ value, setting, onUseDefault }: { value: string; setting: string; onUseDefault?: () => void }) {
  return <span className="flex items-center gap-2">
    <span className="jarvis-value">{value}{!onUseDefault && ' (default)'}</span>
    {onUseDefault && <button type="button" aria-label={`Use default ${setting}`}
      onClick={(event) => {
        // The button goes away, so the keyboard moves to the slider it belongs to.
        event.currentTarget.closest('[data-setting-row]')?.querySelector('input')?.focus();
        onUseDefault();
      }}
      className="text-xs underline underline-offset-2 text-[var(--color-text-secondary)] cursor-pointer">Use default</button>}
  </span>;
}

function SettingRow({ label, description, status, children }: { label: string; description?: string; status?: React.ReactNode; children?: React.ReactNode }) {
  const savedLabel = useContext(SavedSettingContext);
  const failedLabel = useContext(FailedSettingContext);
  const labelId = useId();
  const descriptionId = useId();
  const controlId = useId();
  const [claimed, setClaimed] = useState(false);
  const claimLabel = useCallback(() => setClaimed(true), []);
  const ids = useMemo(
    () => ({
      labelId: label ? labelId : undefined,
      descriptionId: description ? descriptionId : undefined,
      controlId: label ? controlId : undefined,
      claimLabel: label ? claimLabel : undefined,
    }),
    [label, description, labelId, descriptionId, controlId, claimLabel],
  );
  let control = children;
  let labelFor = claimed ? ids.controlId : undefined;
  if (label && isValidElement<Record<string, unknown>>(children) && typeof children.type === 'string') {
    const named = children.props['aria-label'] || children.props['aria-labelledby'];
    if (!named && FORM_TAGS.has(children.type)) {
      const id = (children.props.id as string | undefined) || controlId;
      control = cloneElement(children, { id, 'aria-describedby': ids.descriptionId });
      labelFor = id;
    } else if (!named && children.type === 'div') {
      control = cloneElement(children, { role: 'group', 'aria-labelledby': ids.labelId });
    }
  }
  return (
    <div data-setting-row={label} className="jarvis-settings-row">
      <div className="min-w-0">
        {labelFor ? (
          <label id={ids.labelId} htmlFor={labelFor} className="block text-sm" style={{ color: 'var(--color-text)' }}>{label}</label>
        ) : (
          <div id={ids.labelId} className="text-sm" style={{ color: 'var(--color-text)' }}>{label}</div>
        )}
        {description && (
          <div id={ids.descriptionId} className="text-xs mt-0.5 break-words" style={{ color: 'var(--color-text-secondary)' }}>{description}</div>
        )}
        {status}
        {savedLabel === label && <span role="status" className="text-xs text-[var(--color-success)]">Saved</span>}
        {failedLabel === label && <span role="alert" className="text-xs text-[var(--color-error)]">Could not save in this browser. Try again.</span>}
      </div>
      <SettingRowContext.Provider value={ids}>
        <div className="jarvis-settings-control">{control}</div>
      </SettingRowContext.Provider>
    </div>
  );
}

/** A dot and a word on whether a service behind a setting is up. */
function ServiceStatus({ up, children }: { up: boolean; children: React.ReactNode }) {
  return <div className="jarvis-service"><span className={up ? 'up' : undefined} aria-hidden="true" />{children}</div>;
}

type MemoryStatus =
  | { kind: 'loading' }
  | { kind: 'ready'; memories: Memories }
  | { kind: 'error'; message: string };

export function MemoryStatusRow({
  status,
  onRetry,
  onOpen,
}: {
  status: MemoryStatus;
  onRetry: () => void;
  onOpen: () => void;
}) {
  const memories = status.kind === 'ready' ? status.memories : null;
  const passages = memories?.files.reduce((sum, file) => sum + file.passages, 0) ?? 0;
  const description = status.kind === 'error'
    ? status.message
    : memories?.places.some((group) => !group.readable)
      ? 'Some memories could not be read.'
      : passages
        ? `Not counting ${plural(passages, 'passage', 'passages')} from files.`
        : undefined;
  const label = status.kind === 'loading'
    ? 'Checking...'
    : memories
      ? plural(countMemories(memories), 'memory', 'memories')
      : 'Unavailable';

  return (
    <SettingRow label="Saved memories" description={description}>
      <div className="flex items-center gap-3">
        <span className="text-xs whitespace-nowrap" style={{ color: 'var(--color-text-secondary)' }}>
          {label}
        </span>
        {status.kind === 'error'
          ? <button type="button" onClick={onRetry} className="jarvis-button">Retry</button>
          : <button type="button" onClick={onOpen} className="jarvis-button">View</button>}
      </div>
    </SettingRow>
  );
}

const themeOptions: { value: ThemeMode; label: string; icon: typeof Sun }[] = [
  { value: 'light', label: 'Light', icon: Sun },
  { value: 'dark', label: 'Dark', icon: Moon },
  { value: 'system', label: 'System', icon: Monitor },
];

export function SettingsPage() {
  const inRouter = useInRouterContext();
  return inRouter ? <SettingsContent /> : <MemoryRouter><SettingsContent /></MemoryRouter>;
}

function SettingsContent() {
  const [params, setParams] = useSearchParams();
  const pageRef = useRef<HTMLDivElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const focusHeading = useRef(false);
  const requestedGroup = params.get('section');
  // Existing links to Advanced lead to the connection controls.
  const group = requestedGroup === 'advanced' ? 'features' : SETTINGS_GROUPS.find((item) => item.id === requestedGroup)?.id ?? 'assistant';
  const currentGroup = SETTINGS_GROUPS.find((item) => item.id === group)!;
  const settings = useAppStore((s) => s.settings);
  const updateSettings = useAppStore((s) => s.updateSettings);
  const [apiUrlDraft, setApiUrlDraft] = useState(settings.apiUrl);
  const [apiUrlError, setApiUrlError] = useState('');
  const conversations = useAppStore((s) => s.conversations);
  const serverInfo = useAppStore((s) => s.serverInfo);
  const variation = settings.temperature ?? serverInfo?.temperature ?? 0.7;
  const longestReply = settings.maxTokens ?? serverInfo?.max_tokens ?? 1024;
  const [serverStatus, setServerStatus] = useState<ServerStatus | null>(null);
  const [speechBackendAvailable, setSpeechBackendAvailable] = useState<boolean | null | 'unavailable'>(null);
  const [ttsBackend, setTtsBackend] = useState<{ available: boolean; backend?: string; voice_id?: string; error?: boolean } | null>(null);
  const [voiceAttempt, setVoiceAttempt] = useState(0);
  const [saved, setSaved] = useState(false);
  const [savedLabel, setSavedLabel] = useState<string | null>(null);
  const [saveFailed, setSaveFailed] = useState(false);
  const [failedLabel, setFailedLabel] = useState<string | null>(null);
  const savedTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const selectedModel = useAppStore((s) => s.selectedModel);
  const models = useAppStore((s) => s.models);
  const listedModels = models.filter((model) => !isEmbedOnlyModel(model.id));
  const modelsLoading = useAppStore((s) => s.modelsLoading);
  const setCommandPaletteOpen = useAppStore((s) => s.setCommandPaletteOpen);

  const [memoryStatus, setMemoryStatus] = useState<MemoryStatus>({ kind: 'loading' });
  const memoryRequestId = useRef(0);
  const fileInput = useRef<HTMLInputElement>(null);
  const [pendingImport, setPendingImport] = useState<ConversationStore | null>(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const [dataMessage, setDataMessage] = useState('');
  const requestRunning = useChatRequestRunning();
  const chatsStatus = useAppStore((s) => s.chatsStatus);
  const chatsReady = chatsStatus === 'ready';
  const [chatsBusy, setChatsBusy] = useState(false);

  const refreshMemoryStatus = useCallback(async () => {
    const requestId = ++memoryRequestId.current;
    setMemoryStatus({ kind: 'loading' });
    try {
      const memories = await fetchMemories();
      if (requestId === memoryRequestId.current) {
        setMemoryStatus({ kind: 'ready', memories });
      }
    } catch (error) {
      if (requestId === memoryRequestId.current) {
        setMemoryStatus({
          kind: 'error',
          message: error instanceof Error ? error.message : String(error),
        });
      }
    }
  }, []);

  useEffect(() => {
    if (group !== 'assistant') return;
    void refreshMemoryStatus();
    const onFocus = () => { void refreshMemoryStatus(); };
    window.addEventListener('focus', onFocus);
    return () => {
      window.removeEventListener('focus', onFocus);
      ++memoryRequestId.current;
    };
  }, [group, refreshMemoryStatus, settings.apiUrl]);

  useEffect(() => {
    if (group !== 'voice') return;
    let cancelled = false;
    setSpeechBackendAvailable(null);
    setTtsBackend(null);
    let speechRetry: ReturnType<typeof setTimeout> | undefined;
    // Speech recognition loads after the server starts: show "Checking..."
    // and ask again while the server reports it is still loading.
    const checkSpeech = () => {
      fetchSpeechHealth()
        .then((h) => {
          if (cancelled) return;
          setSpeechBackendAvailable(h.loading ? null : h.available);
          if (h.loading) speechRetry = setTimeout(checkSpeech, 3000);
        })
        .catch(() => {
          if (!cancelled) setSpeechBackendAvailable('unavailable');
        });
    };
    checkSpeech();
    fetchTtsHealth()
      .then((h) => { if (!cancelled) setTtsBackend(h); })
      .catch(() => { if (!cancelled) setTtsBackend({ available: false, error: true }); });
    return () => {
      cancelled = true;
      clearTimeout(speechRetry);
    };
  }, [group, settings.apiUrl, voiceAttempt]);

  useEffect(() => {
    if (group !== 'features') return;
    let current = true;
    setServerStatus(null);
    const timer = setTimeout(() => {
      void checkServerStatus().then((status) => { if (current) setServerStatus(status); });
    }, 500);
    return () => { current = false; clearTimeout(timer); };
  }, [group, settings.apiUrl]);

  useEffect(() => () => clearTimeout(savedTimer.current), []);
  useEffect(() => {
    pageRef.current?.scrollTo({ top: 0 });
    // The link that opened this section is hidden now, so it cannot keep the focus.
    if (focusHeading.current) headingRef.current?.focus();
    focusHeading.current = false;
    clearTimeout(savedTimer.current);
    setSaved(false);
    setSavedLabel(null);
    setSaveFailed(false);
    setFailedLabel(null);
  }, [group]);

  const showSaved = () => {
    setSaveFailed(false);
    setFailedLabel(null);
    clearTimeout(savedTimer.current);
    setSavedLabel(document.activeElement?.closest('[data-setting-row]')?.getAttribute('data-setting-row') ?? null);
    setSaved(true);
    savedTimer.current = setTimeout(() => { setSaved(false); setSavedLabel(null); }, 2000);
  };

  const savePreference = (patch: Parameters<typeof updateSettings>[0]): boolean => {
    try {
      updateSettings(patch);
      showSaved();
      return true;
    } catch {
      clearTimeout(savedTimer.current);
      setSaved(false);
      setSavedLabel(null);
      setSaveFailed(true);
      setFailedLabel(document.activeElement?.closest('[data-setting-row]')?.getAttribute('data-setting-row') ?? null);
      return false;
    }
  };

  const applyApiUrl = () => {
    const url = apiUrlDraft.trim().replace(/\/+$/, '');
    try {
      if (url && !['http:', 'https:'].includes(new URL(url).protocol)) throw new Error();
      setApiUrlError('');
      if (savePreference({ apiUrl: url })) setApiUrlDraft(url);
    } catch {
      setApiUrlError('Enter a full http or https address, or leave it empty to use the current address.');
    }
  };

  const handleExport = async () => {
    try {
      await exportChats();
      setDataMessage('Your chats are in the downloaded file.');
    } catch (error) {
      setDataMessage(error instanceof Error ? error.message : 'Could not export the chats.');
    }
  };

  const readImport = async (file: File) => {
    setDataMessage('');
    try {
      setPendingImport(parseConversationFile(await file.text()));
    } catch (error) {
      setDataMessage(error instanceof Error ? error.message : 'Could not read this file.');
    }
  };

  const replaceChats = async (data: ConversationStore) => {
    setPendingImport(null);
    setConfirmClear(false);
    setChatsBusy(true);
    setDataMessage('');
    try {
      await useAppStore.getState().replaceConversations(data);
      setDataMessage(Object.keys(data.conversations).length ? 'Your chats are replaced by those in the file.' : 'All chats are deleted.');
      showSaved();
    } catch (error) {
      setDataMessage(`Nothing was changed. ${error instanceof Error ? error.message : ''}`.trim());
    }
    setChatsBusy(false);
  };

  return (
    <div ref={pageRef} className="jarvis-settings">
      <div className="jarvis-settings-inner">
        <header className="jarvis-settings-header">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h1>
              Settings
            </h1>
            {saved && (
              <span className="flex items-center gap-1 text-xs px-2 py-1 rounded-full" style={{
                background: 'var(--color-accent-subtle)',
                color: 'var(--color-success)',
              }}>
                <Check size={12} /> Saved
              </span>
            )}
          </div>
          {saveFailed && !failedLabel && <p role="alert" className="text-xs text-[var(--color-error)]">Could not save in this browser. Try again.</p>}
        </header>

        <div className="jarvis-settings-layout">
        <nav aria-label="Settings sections" className="jarvis-settings-nav">
          {SETTINGS_GROUPS.map((item) => <button key={item.id} onClick={() => setParams({ section: item.id })}
            aria-current={group === item.id ? 'page' : undefined}
            type="button"><item.icon size={17} aria-hidden="true" /><span>{item.label}</span></button>)}
        </nav>
        <div className="jarvis-settings-main">
        <div className="jarvis-settings-intro">
          <h2 ref={headingRef} tabIndex={-1}>{currentGroup.label}</h2>
          {group !== 'about' && <p>{group === 'tools' || group === 'memories' || group === 'data' ? 'Saved on the Jarvis server' : 'Saved in this browser'}</p>}
        </div>
        <SettingsGroupContext.Provider value={group}><SavedSettingContext.Provider value={savedLabel}><FailedSettingContext.Provider value={failedLabel}>
        <div className="jarvis-settings-cards">
          {/* Appearance */}
          <Section title="Display">
            <SettingRow label="Theme">
              <div className="flex flex-wrap gap-1 p-0.5 rounded-lg" style={{ background: 'var(--color-bg-secondary)' }}>
                {themeOptions.map((opt) => {
                  const isActive = settings.theme === opt.value;
                  return (
                    <button
                      key={opt.value}
                      aria-pressed={isActive}
                      onClick={() => savePreference({ theme: opt.value })}
                      className="flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition-colors cursor-pointer"
                      style={{
                        background: isActive ? 'var(--color-surface)' : 'transparent',
                        color: 'var(--color-text)',
                        boxShadow: isActive ? 'var(--shadow-sm)' : 'none',
                      }}
                    >
                      <opt.icon size={14} />
                      {opt.label}
                    </button>
                  );
                })}
              </div>
            </SettingRow>
            <SettingRow label="Text size">
              <select
                value={settings.fontSize}
                onChange={(e) => savePreference({ fontSize: e.target.value as any })}
                className="jarvis-field"
              >
                <option value="small">Small</option>
                <option value="default">Default</option>
                <option value="large">Large</option>
              </select>
            </SettingRow>
          </Section>

          {/* Keyboard */}
          <Section title="Keyboard">
            <SettingRow
              label="Single-key shortcuts"
              description="Single letters open pages and run actions when you are not typing. Press ? to see them all."
            >
              <PageShortcutsSwitch
                enabled={settings.pageShortcutsEnabled}
                onToggle={() => savePreference({ pageShortcutsEnabled: !settings.pageShortcutsEnabled })}
              />
            </SettingRow>
          </Section>

          {/* Translation */}
          <Section title="Translation">
            <SettingRow
              label="Translate to"
              description="Words and replies you translate are sent to Google Translate."
            >
              <select
                value={settings.translateLanguage}
                onChange={(e) => savePreference({ translateLanguage: e.target.value })}
                className="jarvis-field"
              >
                {TRANSLATE_LANGUAGES.map((l) => (
                  <option key={l.code} value={l.code}>{l.name}</option>
                ))}
              </select>
            </SettingRow>
            <SettingRow
              label="Double-click a word to translate it"
              description="Anywhere in Jarvis except text boxes and code"
            >
              <Switch
                checked={settings.translateOnDoubleClick}
                onToggle={() => savePreference({ translateOnDoubleClick: !settings.translateOnDoubleClick })}
              />
            </SettingRow>
            <SettingRow
              label="Translate button on selected text"
              description="Select a phrase, then press the button or T"
            >
              <Switch
                checked={settings.translateSelectionButton}
                onToggle={() => savePreference({ translateSelectionButton: !settings.translateSelectionButton })}
              />
            </SettingRow>
          </Section>

          {group === 'tools' && <ToolChoices key={settings.apiUrl} />}

          {group === 'memories' && <MemoryList key={settings.apiUrl} usedInChat={settings.includeMemoryContext} />}

          {/* Connection */}
          <Section title="Connection">
            <SettingRow label="Jarvis server" description={serverStatus?.target}>
              <ServiceStatus up={serverStatus?.engine === 'healthy'}>
                {!serverStatus ? 'Checking...'
                  : serverStatus.reachability === 'unreachable' ? 'Not reachable'
                  : serverStatus.engine === 'healthy' ? 'Running'
                  : serverStatus.engine === 'unhealthy' ? 'Running, model engine not ready' : 'Running, model engine unknown'}
              </ServiceStatus>
            </SettingRow>
            <SettingRow label="Restart" description="For changes to config.toml, or when Jarvis is stuck. Music that Jarvis plays stops.">
              <RestartButton />
            </SettingRow>
            <SettingRow label="Server address" description="Leave empty unless Jarvis runs somewhere else.">
              <div className="flex flex-wrap items-center gap-2"><input
                type="text"
                aria-label="Server address"
                value={apiUrlDraft}
                onChange={(e) => { setApiUrlDraft(e.target.value); setApiUrlError(''); }}
                placeholder="http://localhost:8000"
                className="jarvis-field w-56"
              /><button type="button" disabled={apiUrlDraft.trim() === settings.apiUrl} onClick={applyApiUrl} className="jarvis-button">Apply</button>
              {apiUrlError && <p role="alert" className="text-xs">{apiUrlError}</p>}</div>
            </SettingRow>
            <SettingRow label="API key" description="Only if the server needs one.">
              <input
                type="password"
                value={settings.apiKey}
                onChange={(e) => savePreference({ apiKey: e.target.value })}
                placeholder="OPENJARVIS_API_KEY"
                autoComplete="off"
                className="jarvis-field w-56"
              />
            </SettingRow>
          </Section>

          {/* Models */}
          <Section title="Models">
            <SettingRow label="Model" description={selectedModel && !modelsLoading && !models.some((model) => model.id === selectedModel) ? 'This model is not available. Choose another to continue.' : 'Used until you close or reload Jarvis.'}>
              <button type="button" onClick={() => setCommandPaletteOpen(true)} className="jarvis-button">{selectedModel || 'Choose a model'}<ChevronDown size={14} aria-hidden="true" /></button>
            </SettingRow>
            <SettingRow label="Default model" description="Used each time you open Jarvis.">
              <select value={settings.defaultModel} onChange={(e) => savePreference({ defaultModel: e.target.value })} className="jarvis-field">
                <option value="">{serverInfo?.model ? `Same as the server (${serverInfo.model})` : 'Same as the server'}</option>
                {settings.defaultModel && !listedModels.some((model) => model.id === settings.defaultModel) &&
                  <option value={settings.defaultModel}>{settings.defaultModel}{modelsLoading ? '' : ' (not available)'}</option>}
                {listedModels.map((model) => <option key={model.id} value={model.id}>{model.id}</option>)}
              </select>
            </SettingRow>
            <SettingRow label="Installed in Ollama" description="To add one, run ollama pull and the model name in a terminal.">
              <OllamaModelList />
            </SettingRow>
          </Section>

          {/* Tools */}
          <Section title="Tools">
            <SettingRow label="Web search" description="Tavily API key">
              <ApiKeyInput keyName="TAVILY_API_KEY" placeholder="tvly-..." toolName="web_search" />
            </SettingRow>
          </Section>

          {group === 'features' && <MorningSummarySettings key={settings.apiUrl} />}

          {/* Memory */}
          <Section title="Memory">
            <MemoryStatusRow status={memoryStatus} onRetry={() => { void refreshMemoryStatus(); }} onOpen={() => { focusHeading.current = true; setParams({ section: 'memories' }); }} />
            <SettingRow label="Use memories in Chat replies" description="When this is off, replies still use what is under About you and Notes. Koi is not affected.">
              <Switch
                checked={settings.includeMemoryContext}
                onToggle={() => savePreference({ includeMemoryContext: !settings.includeMemoryContext })}
              />
            </SettingRow>
          </Section>

          {/* Model defaults */}
          <Section title="Reply tuning">
            <SettingRow label="Reply variation" status={<ReplySetting value={String(variation)} setting="reply variation" onUseDefault={settings.temperature === null ? undefined : () => savePreference({ temperature: null })} />} description="For Chat, not Koi. Lower keeps replies consistent. Higher makes them more varied, and mistakes with tools more likely.">
              <input
                type="range"
                min="0"
                max="2"
                step="0.1"
                value={variation}
                aria-valuetext={String(variation)}
                onChange={(e) => savePreference({ temperature: parseFloat(e.target.value) })}
                className="w-44 cursor-pointer accent-[var(--color-accent)]"
              />
            </SettingRow>
            <SettingRow label="Longest reply" status={<ReplySetting value={`${longestReply.toLocaleString()} tokens`} setting="longest reply" onUseDefault={settings.maxTokens === null ? undefined : () => savePreference({ maxTokens: null })} />} description="For Chat, not Koi. A longer reply is cut off here.">
              <input
                type="range"
                min="256"
                max={REPLY_TOKENS_MAX}
                step="256"
                value={longestReply}
                aria-valuetext={`${longestReply} tokens`}
                onChange={(e) => savePreference({ maxTokens: parseInt(e.target.value) })}
                className="w-44 cursor-pointer accent-[var(--color-accent)]"
              />
            </SettingRow>
          </Section>

          {/* Speech */}
          <Section title="Speech">
            <SettingRow label="Dictation" description="Speak into the message box with the mic button."
              status={<ServiceStatus up={speechBackendAvailable === true}>
                {speechBackendAvailable === null ? 'Checking speech recognition...'
                  : speechBackendAvailable === 'unavailable' ? 'Could not check speech recognition'
                  : speechBackendAvailable ? 'Speech recognition ready' : 'Speech recognition not set up'}
              </ServiceStatus>}>
              <Switch
                checked={settings.speechEnabled}
                onToggle={() => savePreference({ speechEnabled: !settings.speechEnabled })}
              />
            </SettingRow>
            <SettingRow label="Read-aloud button" description="Shown on each reply in Chat."
              status={<ServiceStatus up={!!ttsBackend?.available}>
                {ttsBackend === null ? 'Checking the voice...'
                  : ttsBackend.error ? 'Could not check the voice'
                  : ttsBackend.available ? `Voice: ${ttsBackend.voice_id || ttsBackend.backend}` : 'No voice set up'}
              </ServiceStatus>}>
              <Switch
                checked={settings.voiceOutputEnabled}
                onToggle={() => savePreference({ voiceOutputEnabled: !settings.voiceOutputEnabled })}
              />
            </SettingRow>
            <SettingRow label="Read replies aloud automatically" description={settings.voiceOutputEnabled ? undefined : 'Turn on the read-aloud button first.'}>
              <Switch
                checked={settings.voiceAutoplay}
                disabled={!settings.voiceOutputEnabled}
                onToggle={() => savePreference({ voiceAutoplay: !settings.voiceAutoplay })}
              />
            </SettingRow>
            {(speechBackendAvailable === 'unavailable' || ttsBackend?.error) && (
              <button type="button" onClick={() => setVoiceAttempt((n) => n + 1)} className="jarvis-button mt-2">Check speech again</button>
            )}
            {speechBackendAvailable === false && (
              <div className="text-xs mt-2 px-1" style={{ color: 'var(--color-text-tertiary)' }}>
                Dictation needs a speech backend such as faster-whisper. See the{' '}
                <a href="https://open-jarvis.github.io/OpenJarvis/user-guide/tools/" target="_blank" rel="noopener noreferrer" className="underline" style={{ color: 'var(--color-accent)' }}>speech setup documentation</a>.
              </div>
            )}
          </Section>

          {/* Data */}
          {group === 'data' && <Backups key={settings.apiUrl} />}
          <Section title="Chats">
            <p className="text-xs mb-2 text-[var(--color-text-secondary)]">
              Jarvis keeps your chats in the file chats.db on the computer it runs on, so every browser shows the same ones. Chats with Koi are not kept: she remembers the last 24 messages until she is closed.
            </p>
            <SettingRow label="Export and import" description={chatsReady ? (conversations.length === 1 ? '1 chat' : conversations.length + ' chats') : CHATS_NOTE[chatsStatus]}>
              <div className="flex flex-wrap gap-2">
                <button disabled={!chatsReady} onClick={() => void handleExport()} type="button" className="jarvis-button">
                  <Download size={14} aria-hidden="true" /> Export
                </button>
                <button disabled={!chatsReady || chatsBusy || requestRunning} onClick={() => fileInput.current?.click()} type="button" className="jarvis-button">
                  <Upload size={14} aria-hidden="true" /> Import
                </button>
                <input ref={fileInput} type="file" accept=".json,application/json" className="hidden" onChange={(event) => {
                  const file = event.target.files?.[0];
                  event.target.value = '';
                  if (file) void readImport(file);
                }} />
              </div>
            </SettingRow>
            <SettingRow label="Clear all chats" description="Deletes every chat, and takes its requests and replies out of the traces under Insights. Backups made before still have the chats. Koi is not affected. Her requests are deleted from the traces after 30 days.">
              <button disabled={!chatsReady || chatsBusy || requestRunning || conversations.length === 0} onClick={() => setConfirmClear(true)}
                type="button" className="jarvis-button danger">
                <Trash2 size={14} aria-hidden="true" /> Clear chats
              </button>
            </SettingRow>
            {requestRunning && <p className="text-xs">Wait for the current reply to finish before importing or clearing chats.</p>}
            {dataMessage && <p role="status" className="text-sm mt-2">{dataMessage}</p>}
            {group === 'data' && <OldChats key={settings.apiUrl} />}
            {pendingImport && <ChatChangeDialog title="Replace all chats?" confirmLabel="Replace chats"
              description={'This file contains ' + Object.keys(pendingImport.conversations).length + ' chats. They take the place of the ' + conversations.length + ' chats Jarvis has now, which are deleted, also from an older copy in this browser. Export them first if you want to keep them.'}
              onCancel={() => setPendingImport(null)} onConfirm={() => void replaceChats(pendingImport)}>
              <button onClick={() => void handleExport()} className="text-sm underline text-left cursor-pointer">Export current chats</button>
            </ChatChangeDialog>}
            {confirmClear && <ChatChangeDialog title="Delete all chats?" confirmLabel="Clear chats"
              description={(conversations.length === 1
                ? 'This deletes 1 chat, also from an older copy in this browser, and takes its requests and replies out of the traces under Insights. Backups made before still have it until those are deleted.'
                : 'This deletes ' + conversations.length + ' chats, also from an older copy in this browser, and takes their requests and replies out of the traces under Insights. Backups made before still have them until those are deleted.')
                + ' Koi is not affected. Her requests are deleted from the traces after 30 days.'
                + olderTracesNote(Math.min(...conversations.map((chat) => chat.createdAt)))}
              onCancel={() => setConfirmClear(false)} onConfirm={() => void replaceChats(emptyConversationStore())} />}
          </Section>

          {/* About */}
          <Section title="Koi-Jarvis">
            <div className="text-sm" style={{ color: 'var(--color-text-secondary)' }}>
              <div className="flex flex-wrap gap-4 mt-2 text-sm underline underline-offset-2">
                <a
                  href="https://openjarvis.stanford.edu/"
                  target="_blank"
                  rel="noopener noreferrer"
                  style={{ color: 'var(--color-accent)' }}
                >
                  OpenJarvis project site
                </a>
                <a
                  href="https://open-jarvis.github.io/OpenJarvis/"
                  target="_blank"
                  rel="noopener noreferrer"
                  style={{ color: 'var(--color-accent)' }}
                >
                  OpenJarvis documentation
                </a>
              </div>
            </div>
          </Section>
          {(['assistant', 'appearance', 'voice'].includes(group)) && <button type="button" className="self-start text-[0.8125rem] underline underline-offset-2 text-[var(--color-text-secondary)] cursor-pointer" onClick={() => {
            if (group === 'assistant') savePreference({ defaultModel: '', includeMemoryContext: true, temperature: null, maxTokens: null });
            if (group === 'appearance') savePreference({ theme: 'system', fontSize: 'default', pageShortcutsEnabled: true });
            if (group === 'voice') savePreference({ speechEnabled: false, voiceOutputEnabled: false, voiceAutoplay: false,
              translateLanguage: DEFAULT_TRANSLATE_TARGET, translateOnDoubleClick: true, translateSelectionButton: true });
          }}>Reset {currentGroup.label.toLowerCase()} settings</button>}
        </div>
        </FailedSettingContext.Provider></SavedSettingContext.Provider></SettingsGroupContext.Provider>
        </div>
        </div>
      </div>
    </div>
  );
}

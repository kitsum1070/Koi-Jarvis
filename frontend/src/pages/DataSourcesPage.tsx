import { useEffect, useState, useCallback, useRef } from 'react';
import { useSearchParams } from 'react-router';
import { motion } from 'motion/react';
import { useAppStore, type CachedConnector } from '../lib/store';
import { handleTabListKeys } from '../lib/keyboard-nav';
import {
  fetchManagedAgents,
  fetchAgentChannels,
  fetchChannelStatuses,
  bindAgentChannel,
  unbindAgentChannel,
  createManagedAgent,
  getMemoryStats,
  searchMemory,
  storeMemory,
  indexMemoryPath,
  deleteEarlierUpload,
  type EarlierUpload,
  type KeptApartFile,
  type SkippedFile,
} from '../lib/api';
import type { ChannelBinding, ChannelStatus, ManagedAgent, MemoryStats, MemorySearchResult } from '../lib/api';
import { apiFetch } from '../lib/api';
import {
  Database, MessageSquare, Loader2, Brain, Search, FolderOpen, FileText,
  Mail, Hash, MessageCircle, CalendarDays, Contact, StickyNote, BookText,
  Package, Upload, Link2, PhoneCall,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { CONNECTOR_DESCRIPTIONS, SOURCE_CATALOG } from '../types/connectors';
import type { ConnectorInfo, ConnectRequest, ConnectorMeta, SetupStep, SyncStatus, OAuthSetupInfo } from '../types/connectors';
import { listConnectors, connectSource, disconnectSourceUntilComplete, getConnector, getSyncStatus, triggerSync, SignInCancelled, startServerOAuth, waitUntilConnected } from '../lib/connectors-api';
import { ChatChangeDialog } from '../components/Chat/ChatChangeDialog';
import { TextMessagesCard } from '../components/Messaging/TextMessagesCard';
import { describeChannel, MESSAGING_CHANNELS, type MessagingChannelConfig } from '../lib/messaging-channels';
import '../components/Dashboard/dashboard.css';
import './settings-page.css';

// ---------------------------------------------------------------------------
// Inline connect form (reused from AgentsPage pattern)
// ---------------------------------------------------------------------------

function InlineConnectForm({
  fields,
  loading,
  disabled = false,
  onSubmit,
}: {
  fields: NonNullable<ConnectorMeta['inputFields']>;
  loading: boolean;
  disabled?: boolean;
  onSubmit: (req: ConnectRequest) => void;
}) {
  const [inputs, setInputs] = useState<Record<string, string>>(() =>
    Object.fromEntries(fields.map((field) => [field.name, field.defaultValue || ''])),
  );

  const update = (name: string, value: string) =>
    setInputs((p) => ({ ...p, [name]: value }));

  const allFilled = fields
    .filter((field) => field.required !== false)
    .every((field) => inputs[field.name]?.trim());
  const submitDisabled = loading || disabled || !allFilled;

  const submit = () => {
    const req: ConnectRequest = {};
    for (const f of fields) {
      if (f.name === 'email') req.email = inputs.email;
      else if (f.name === 'password') req.password = inputs.password;
      else if (f.name === 'token') req.token = inputs.token;
      else if (f.name === 'path') req.path = inputs.path;
      else if (f.name === 'host' && inputs.host?.trim()) req.host = inputs.host.trim();
      else if (f.name === 'port' && inputs.port?.trim()) req.port = Number(inputs.port);
      else if (f.name === 'security' && (inputs.security === 'tls' || inputs.security === 'starttls')) {
        req.security = inputs.security;
      }
      else req.config = { ...(req.config || {}), [f.name]: inputs[f.name] };
    }
    if (req.email && req.password) {
      req.token = `${req.email}:${req.password}`;
      req.code = req.token;
    }
    if (req.token && !req.code) req.code = req.token;
    onSubmit(req);
  };

  return (
    <div>
      {fields.map((f) => (
        f.type === 'select' ? (
          <select
            key={f.name}
            value={inputs[f.name] || f.defaultValue || ''}
            onChange={(e) => update(f.name, e.target.value)}
            aria-label={f.placeholder}
            style={{
              width: '100%', padding: '7px 10px',
              background: 'var(--color-bg)',
              border: '1px solid var(--color-border)',
              borderRadius: 4, color: 'var(--color-text)',
              fontSize: '0.75rem', marginBottom: 6,
              boxSizing: 'border-box',
            }}
          >
            {(f.options || []).map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
        ) : (
          <input
            key={f.name}
            value={inputs[f.name] || ''}
            onChange={(e) => update(f.name, e.target.value)}
            placeholder={f.placeholder}
            type={f.type || 'text'}
            aria-label={f.placeholder}
            required={f.required !== false}
            style={{
              width: '100%', padding: '7px 10px',
              background: 'var(--color-bg)',
              border: '1px solid var(--color-border)',
              borderRadius: 4, color: 'var(--color-text)',
              fontSize: '0.75rem', marginBottom: 6,
              boxSizing: 'border-box',
            }}
          />
        )
      ))}
      <button
        onClick={submit}
        disabled={submitDisabled}
        style={{
          width: '100%', padding: 8,
          background: submitDisabled ? 'var(--color-disabled-bg)' : 'var(--color-accent)',
          color: submitDisabled ? 'var(--color-text-tertiary)' : 'var(--color-on-accent)', border: 'none',
          borderRadius: 6, fontSize: '0.75rem',
          cursor: submitDisabled ? 'default' : 'pointer',
        }}
      >
        Connect
      </button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Generic fallback connect panel — for any backend connector that has no
// hardcoded SOURCE_CATALOG entry (no `steps`). Without this, expanding such
// a connector's "+ Add" card rendered nothing at all: no button, no input,
// no explanation, just an empty box (e.g. Spotify, Strava, Oura, GitHub
// Notifications, Google Tasks, Weather, and the Apple/News local sources).
// Branches on auth_type using the same primitives the hardcoded catalog
// entries already use (InlineConnectForm, oauth start+poll).
// ---------------------------------------------------------------------------

function providerName(provider: string): string {
  return provider.charAt(0).toUpperCase() + provider.slice(1);
}

function GenericConnectPanel({
  connectorId,
  displayName,
  authType,
  loading,
  disabled = false,
  onConnect,
  onOAuthStart,
}: {
  connectorId: string;
  displayName: string;
  authType: string;
  loading: boolean;
  disabled?: boolean;
  onConnect: (req: ConnectRequest) => void;
  onOAuthStart: () => void;
}) {
  const [oauthSetup, setOauthSetup] = useState<OAuthSetupInfo | null>(null);
  const [feedUrls, setFeedUrls] = useState('');

  useEffect(() => {
    if (authType !== 'oauth') return;
    let cancelled = false;
    getConnector(connectorId)
      .then((info) => {
        if (!cancelled) setOauthSetup(info.oauth_setup ?? null);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [connectorId, authType]);

  if (authType === 'local') {
    if (connectorId === 'news_rss') {
      const feeds = feedUrls
        .split('\n')
        .map((url) => url.trim())
        .filter(Boolean)
        .map((url) => ({ url }));
      return (
        <div>
          <div style={{ fontSize: '0.75rem', color: 'var(--color-text-secondary)', marginBottom: 10 }}>
            Add one RSS or Atom feed URL per line.
          </div>
          <textarea
            value={feedUrls}
            onChange={(event) => setFeedUrls(event.target.value)}
            aria-label="Feed URLs"
            placeholder={'https://example.com/feed.xml\nhttps://example.org/rss'}
            rows={4}
            style={{ width: '100%', padding: '7px 10px', background: 'var(--color-bg)', border: '1px solid var(--color-border)', borderRadius: 4, color: 'var(--color-text)', fontSize: '0.75rem', marginBottom: 6, boxSizing: 'border-box' }}
          />
          <button
            onClick={() => onConnect({ config: { feeds } })}
            disabled={loading || disabled || feeds.length === 0}
            style={{ width: '100%', padding: 8, background: loading || disabled || feeds.length === 0 ? 'var(--color-disabled-bg)' : 'var(--color-accent)', color: loading || disabled || feeds.length === 0 ? 'var(--color-text-tertiary)' : 'var(--color-on-accent)', border: 'none', borderRadius: 6, fontSize: '0.75rem', cursor: loading || disabled || feeds.length === 0 ? 'default' : 'pointer' }}
          >
            {loading ? 'Connecting...' : 'Save feeds'}
          </button>
        </div>
      );
    }
    return (
      <div>
        <div style={{ fontSize: '0.75rem', color: 'var(--color-text-secondary)', marginBottom: 10 }}>
          Reads data on this device. Grant access if asked.
        </div>
        <button
          onClick={() => onConnect({})}
          disabled={loading || disabled}
          style={{
            width: '100%', padding: 8,
            background: loading || disabled ? 'var(--color-disabled-bg)' : 'var(--color-accent)',
            color: loading || disabled ? 'var(--color-text-tertiary)' : 'var(--color-on-accent)', border: 'none',
            borderRadius: 6, fontSize: '0.75rem',
            cursor: loading || disabled ? 'default' : 'pointer',
          }}
        >
          {loading ? 'Connecting...' : `Connect ${displayName}`}
        </button>
      </div>
    );
  }

  if (authType === 'token') {
    return (
      <div>
        <InlineConnectForm
          fields={connectorId === 'weather'
            ? [
                { name: 'token', placeholder: 'OpenWeather API key', type: 'password' },
                { name: 'location', placeholder: 'City, country (for example London,GB)', type: 'text' },
              ]
            : [{ name: 'token', placeholder: `${displayName} API token`, type: 'password' }]}
          loading={loading}
          disabled={disabled}
          onSubmit={onConnect}
        />
      </div>
    );
  }

  // auth_type === 'oauth' (default for anything else without a catalog entry)
  if (oauthSetup?.has_credentials) {
    return (
      <div>
        <div style={{ fontSize: '0.75rem', color: 'var(--color-text-secondary)', marginBottom: 10 }}>
          App credentials are already set up.
        </div>
        <button
          onClick={onOAuthStart}
          disabled={loading || disabled}
          style={{
            width: '100%', padding: 8,
            background: loading || disabled ? 'var(--color-disabled-bg)' : 'var(--color-accent)',
            color: loading || disabled ? 'var(--color-text-tertiary)' : 'var(--color-on-accent)', border: 'none',
            borderRadius: 6, fontSize: '0.75rem',
            cursor: loading || disabled ? 'default' : 'pointer',
          }}
        >
          {loading ? 'Connecting...' : `Continue with ${providerName(oauthSetup.provider) || displayName}`}
        </button>
      </div>
    );
  }

  return (
    <div>
      {oauthSetup && !oauthSetup.has_credentials && (
        <div style={{
          background: 'var(--color-bg)',
          border: '1px solid var(--color-border)',
          borderRadius: 6, padding: 10, marginBottom: 10,
        }}>
          <div style={{ color: 'var(--color-accent)', fontSize: '0.75rem', fontWeight: 600, marginBottom: 3 }}>
            SETUP REQUIRED
          </div>
          <div style={{ fontSize: '0.75rem', marginBottom: 6 }}>{oauthSetup.setup_hint}</div>
          <a
            href={oauthSetup.setup_url}
            target="_blank"
            rel="noopener noreferrer"
            style={{ color: 'var(--color-accent)', fontSize: '0.75rem', textDecoration: 'underline' }}
          >
            Open developer dashboard &rarr;
          </a>
        </div>
      )}
      <InlineConnectForm
        fields={[
          { name: 'email', placeholder: 'Client ID', type: 'text' },
          { name: 'password', placeholder: 'Client Secret', type: 'password' },
        ]}
        loading={loading}
        disabled={disabled}
        onSubmit={onConnect}
      />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Upload / Paste form
// ---------------------------------------------------------------------------

const ACCEPTED_EXTENSIONS = '.txt,.md,.pdf,.docx,.pptx,.csv';

function UploadForm({ onDone }: { onDone?: () => void }) {
  const [tab, setTab] = useState<'paste' | 'upload'>('paste');
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [files, setFiles] = useState<File[]>([]);
  const fileInput = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState('');
  const [skipped, setSkipped] = useState<SkippedFile[]>([]);
  const [keptApart, setKeptApart] = useState<KeptApartFile[]>([]);
  const [error, setError] = useState('');

  const handlePaste = async () => {
    if (!content.trim()) return;
    setBusy(true);
    setError('');
    setResult('');
    try {
      const res = await apiFetch('/v1/connectors/upload/ingest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: title.trim(), content }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || `Upload failed: ${res.status}`);
      }
      const data = await res.json();
      setResult(data.chunks_added ? 'Added' : 'Nothing to add');
      setTitle('');
      setContent('');
      onDone?.();
    } catch (err: any) {
      setError(err.message || 'Upload failed');
    } finally {
      setBusy(false);
    }
  };

  const handleUpload = async () => {
    if (files.length === 0) return;
    setBusy(true);
    setError('');
    setResult('');
    try {
      const formData = new FormData();
      for (const f of files) formData.append('files', f);
      if (title.trim()) formData.append('title', title.trim());

      const res = await apiFetch('/v1/connectors/upload/ingest/files', {
        method: 'POST',
        body: formData,
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || `Upload failed: ${res.status}`);
      }
      const data = await res.json();
      setResult(uploadResult(data.files_added ?? 0, data.unchanged ?? []));
      setSkipped(data.skipped ?? []);
      setKeptApart(data.kept_apart ?? []);
      setFiles([]);
      // Otherwise choosing the same file again, after editing it, does nothing.
      if (fileInput.current) fileInput.current.value = '';
      setTitle('');
      onDone?.();
    } catch (err: any) {
      setError(err.message || 'Upload failed');
    } finally {
      setBusy(false);
    }
  };

  const tabStyle = (active: boolean): React.CSSProperties => ({
    flex: 1, padding: '6px 0', textAlign: 'center',
    fontSize: '0.75rem', fontWeight: 600, cursor: 'pointer',
    background: active ? 'var(--color-accent)' : 'transparent',
    color: active ? 'var(--color-on-accent)' : 'var(--color-text-secondary)',
    border: 'none', borderRadius: 4,
  });

  const inputStyle: React.CSSProperties = {
    width: '100%', padding: '7px 10px',
    background: 'var(--color-bg)',
    border: '1px solid var(--color-border)',
    borderRadius: 4, color: 'var(--color-text)',
    fontSize: '0.75rem', marginBottom: 6,
    boxSizing: 'border-box' as const,
  };

  return (
    <div>
      {/* Tab bar */}
      <div
        role="tablist"
        aria-label="Add documents"
        onKeyDown={handleTabListKeys}
        style={{ display: 'flex', gap: 4, marginBottom: 10,
          background: 'var(--color-bg)', borderRadius: 6, padding: 2 }}
      >
        <button
          role="tab"
          aria-selected={tab === 'paste'}
          tabIndex={tab === 'paste' ? 0 : -1}
          style={tabStyle(tab === 'paste')}
          onClick={() => setTab('paste')}
        >
          Paste Text
        </button>
        <button
          role="tab"
          aria-selected={tab === 'upload'}
          tabIndex={tab === 'upload' ? 0 : -1}
          style={tabStyle(tab === 'upload')}
          onClick={() => setTab('upload')}
        >
          Upload Files
        </button>
      </div>

      {/* Title input (shared) */}
      <input
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        placeholder="Title (optional)" aria-label="Title"
        style={inputStyle}
      />

      {tab === 'paste' && (
        <>
          <textarea
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder="Paste text" aria-label="Text"
            rows={6}
            style={{
              ...inputStyle,
              resize: 'vertical',
              fontFamily: 'inherit',
              minHeight: 100,
            }}
          />
          <button
            onClick={handlePaste}
            disabled={busy || !content.trim()}
            style={{
              width: '100%', padding: 8,
              background: busy || !content.trim() ? 'var(--color-disabled-bg)' : 'var(--color-accent)',
              color: busy || !content.trim() ? 'var(--color-text-tertiary)' : 'var(--color-on-accent)', border: 'none',
              borderRadius: 6, fontSize: '0.75rem', cursor: 'pointer',
            }}
          >
            {busy ? 'Adding...' : 'Add'}
          </button>
        </>
      )}

      {tab === 'upload' && (
        <>
          <input
            ref={fileInput}
            type="file"
            aria-label="Files"
            multiple
            accept={ACCEPTED_EXTENSIONS}
            onChange={(e) => {
              const selected = Array.from(e.target.files || []);
              setFiles(selected);
              setSkipped([]);
              setKeptApart([]);
            }}
            style={{ ...inputStyle, padding: 6 }}
          />
          {files.length > 0 && (
            <div style={{ fontSize: '0.75rem', color: 'var(--color-text-secondary)', marginBottom: 6 }}>
              {files.map((f) => f.name).join(', ')}
            </div>
          )}
          <button
            onClick={handleUpload}
            disabled={busy || files.length === 0}
            style={{
              width: '100%', padding: 8,
              background: busy || files.length === 0 ? 'var(--color-disabled-bg)' : 'var(--color-accent)',
              color: busy || files.length === 0 ? 'var(--color-text-tertiary)' : 'var(--color-on-accent)', border: 'none',
              borderRadius: 6, fontSize: '0.75rem', cursor: 'pointer',
            }}
          >
            {busy ? 'Uploading...' : 'Upload'}
          </button>
        </>
      )}

      {result && (
        <div style={{ fontSize: '0.75rem', color: 'var(--color-success)', marginTop: 8 }}>
          {result}
        </div>
      )}
      <div role="status" className="text-xs">
        <KeptApartFiles files={keptApart} />
        <SkippedFiles files={skipped} />
      </div>
      {error && (
        <div style={{ fontSize: '0.75rem', color: 'var(--color-error)', marginTop: 8 }}>
          {error}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Icon map
// ---------------------------------------------------------------------------

const iconMap: Record<string, LucideIcon> = {
  gmail: Mail,
  gmail_imap: Mail,
  gmail_api: Mail,
  outlook: Mail,
  slack: Hash,
  imessage: MessageCircle,
  whatsapp: PhoneCall,
  gdrive: FolderOpen,
  dropbox: Package,
  notion: BookText,
  obsidian: FileText,
  apple_notes: StickyNote,
  granola: FileText,
  gcalendar: CalendarDays,
  gcontacts: Contact,
  apple_contacts: Contact,
  upload: Upload,
};

const IconFor = ({ id, size = 18 }: { id: string; size?: number }) => {
  const Ico = iconMap[id] ?? Link2;
  return <Ico size={size} />;
};

// The Gmail card unifies the OAuth (`gmail`) and IMAP (`gmail_imap`) backend
// connectors — both should resolve to the gmail_imap catalog entry so the
// connected card shows the same name, unit label, and troubleshooting tips
// regardless of which underlying flow the user picked.
function metaFor(connectorId: string) {
  const id = connectorId === 'gmail' ? 'gmail_imap' : connectorId;
  return SOURCE_CATALOG.find((s) => s.connector_id === id);
}

function SetupSteps({ steps }: { steps: SetupStep[] }) {
  return (
    <>
      {steps.map((step, i) => (
        <div
          key={i}
          style={{
            background: 'var(--color-bg)',
            border: '1px solid var(--color-border)',
            borderRadius: 6, padding: 10,
            marginBottom: 8,
          }}
        >
          <div style={{ color: 'var(--color-accent)', fontSize: '0.75rem', fontWeight: 600, marginBottom: 3 }}>
            STEP {i + 1}
          </div>
          <div style={{ fontSize: '0.75rem', marginBottom: step.url ? 4 : 0 }}>{step.label}</div>
          {step.url && (
            <a
              href={step.url}
              target="_blank"
              rel="noopener noreferrer"
              style={{ color: 'var(--color-accent)', fontSize: '0.75rem', textDecoration: 'underline' }}
            >
              {step.urlLabel || 'Open'} &rarr;
            </a>
          )}
        </div>
      ))}
    </>
  );
}

export function ConnectProgress({ stage, onCancel }: {
  stage: string;
  /** Set while a sign-in window is open. */
  onCancel?: () => void;
}) {
  if (!stage) return null;
  return (
    <div style={{ marginTop: 8 }}>
      <div role="status" style={{
        display: 'flex', alignItems: 'center', gap: 6,
        fontSize: '0.75rem', color: 'var(--color-warning)',
      }}>
        <div className="animate-spin" style={{
          width: 12, height: 12, borderRadius: '50%',
          border: '2px solid var(--color-warning)',
          borderTopColor: 'transparent',
        }} />
        {stage}
      </div>
      <div style={{
        height: 3, borderRadius: 2, marginTop: 6,
        background: 'var(--color-bg-tertiary)',
        overflow: 'hidden',
      }}>
        <div style={{
          height: '100%', borderRadius: 2, background: 'var(--color-warning)',
          width: stage.includes('Sync') ? '75%' : stage.includes('sign in') ? '25%' : '50%',
          transition: 'width 0.5s ease',
        }} />
      </div>
      {onCancel && (
        <button type="button" className="jarvis-button" style={{ marginTop: 8 }} onClick={onCancel}>
          Cancel sign-in
        </button>
      )}
    </div>
  );
}

/** Whether a source is reached with a sign-in, rather than files on this PC. */
export function hasSignIn(authType: string | undefined): boolean {
  return authType === 'oauth' || authType === 'token';
}

export function ReconnectForm({
  connectorId,
  displayName,
  authType,
  setup,
  loading,
  disabled = false,
  onConnect,
  onSignIn,
}: {
  connectorId: string;
  displayName: string;
  authType: string;
  setup: OAuthSetupInfo | null;
  loading: boolean;
  disabled?: boolean;
  onConnect: (req: ConnectRequest) => void;
  onSignIn: () => void;
}) {
  const meta = metaFor(connectorId);

  if (setup?.has_credentials) {
    return (
      <button type="button" className="jarvis-button" onClick={onSignIn} disabled={loading || disabled}>
        {loading ? 'Connecting...' : `Sign in with ${providerName(setup.provider)}`}
      </button>
    );
  }
  if (!setup && meta?.inputFields) {
    return (
      <>
        {meta.steps && <SetupSteps steps={meta.steps} />}
        <InlineConnectForm fields={meta.inputFields} loading={loading} disabled={disabled} onSubmit={onConnect} />
      </>
    );
  }
  return (
    <GenericConnectPanel
      connectorId={connectorId}
      displayName={displayName}
      authType={authType}
      loading={loading}
      disabled={disabled}
      onConnect={onConnect}
      onOAuthStart={onSignIn}
    />
  );
}

function ReconnectPanel(props: Omit<Parameters<typeof ReconnectForm>[0], 'setup'>) {
  const { connectorId } = props;
  const [setup, setSetup] = useState<OAuthSetupInfo | null | undefined>(undefined);
  const [failed, setFailed] = useState(false);

  const load = useCallback(() => {
    setFailed(false);
    getConnector(connectorId)
      .then((info) => setSetup(info.oauth_setup ?? null))
      .catch(() => setFailed(true));
  }, [connectorId]);
  useEffect(load, [load]);

  return (
    <>
      <div style={{ fontSize: '0.75rem', color: 'var(--color-text-secondary)', marginBottom: 10 }}>
        Everything already indexed stays. To switch to another account, disconnect first.
      </div>
      {failed ? (
        <p className="dash-note" role="alert">
          Could not load the sign-in. <button type="button" className="dash-link" onClick={load}>Try again</button>
        </p>
      ) : setup === undefined ? (
        <p className="dash-note">Loading…</p>
      ) : (
        <ReconnectForm {...props} setup={setup} />
      )}
    </>
  );
}

// Advanced OAuth disclosure for the unified Gmail card. Hidden by default;
// expands to a Client ID + Client Secret form that POSTs to the OAuth
// `gmail` backend connector. Lives here rather than in SOURCE_CATALOG
// because the Gmail card is the only one with a dual-flow shape.
function GmailOAuthAdvanced({
  loading,
  disabled = false,
  onConnect,
}: {
  loading: boolean;
  disabled?: boolean;
  onConnect: (req: ConnectRequest) => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div style={{ marginTop: 12 }}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        disabled={disabled}
        style={{
          background: 'transparent',
          border: 'none',
          padding: 0,
          fontSize: '0.75rem',
          color: 'var(--color-text-tertiary)',
          cursor: disabled ? 'default' : 'pointer',
          opacity: disabled ? 0.5 : 1,
          textDecoration: 'underline',
        }}
      >
        {open ? 'Hide Google OAuth' : 'Use Google OAuth instead'}
      </button>
      {open && (
        <div
          style={{
            marginTop: 8,
            padding: 10,
            background: 'var(--color-bg)',
            border: '1px solid var(--color-border)',
            borderRadius: 6,
          }}
        >
          <div style={{ fontSize: '0.75rem', color: 'var(--color-text-tertiary)', marginBottom: 8 }}>
            Enable the Gmail API, create a Desktop OAuth client in{' '}
            <a
              href="https://console.cloud.google.com/apis/credentials"
              target="_blank"
              rel="noopener noreferrer"
              style={{ color: 'var(--color-accent)', textDecoration: 'underline' }}
            >
              Google Cloud Credentials
            </a>
            , then paste its Client ID and Client Secret.
          </div>
          <InlineConnectForm
            fields={[
              { name: 'email', placeholder: 'Client ID', type: 'text' },
              { name: 'password', placeholder: 'Client Secret', type: 'password' },
            ]}
            loading={loading}
            disabled={disabled}
            onSubmit={onConnect}
          />
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Data Sources section
// ---------------------------------------------------------------------------

// Sync status display component with progress bar
function formatTimeAgo(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return null;
  const diffSec = (Date.now() - t) / 1000;
  if (diffSec < 30) return 'just now';
  if (diffSec < 60) return 'less than a min ago';
  if (diffSec < 3600) {
    const m = Math.round(diffSec / 60);
    return `${m} min${m === 1 ? '' : 's'} ago`;
  }
  if (diffSec < 86400) {
    const h = Math.round(diffSec / 3600);
    return `${h} hr${h === 1 ? '' : 's'} ago`;
  }
  const d = Math.round(diffSec / 86400);
  return `${d} day${d === 1 ? '' : 's'} ago`;
}

/** Render how far back the corpus extends, given the oldest indexed
 *  item's timestamp. Returns null when there isn't enough data yet. */
function formatBacklogRange(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return null;
  const days = (Date.now() - t) / 86400_000;
  if (days < 7) return 'past few days';
  if (days < 30) return 'past month';
  if (days < 90) return 'past 3 months';
  if (days < 365) return 'past year';
  const years = Math.round(days / 365);
  return `past ${years} year${years === 1 ? '' : 's'}`;
}

export function SyncStatusDisplay({
  chunks,
  sync,
  unitLabel,
  connectorId,
  disabled = false,
  onSyncTriggered,
}: {
  chunks: number;
  sync: SyncStatus | undefined;
  unitLabel: string;
  connectorId: string;
  disabled?: boolean;
  onSyncTriggered: () => void;
}) {
  const [syncing, setSyncing] = useState(false);
  const [syncError, setSyncError] = useState('');

  const handleSync = async () => {
    if (disabled || sync?.state === 'stopping') return;
    setSyncing(true);
    setSyncError('');
    try {
      await triggerSync(connectorId);
      onSyncTriggered();
    } catch (err: any) {
      setSyncError(err.message || 'Sync failed');
    } finally {
      setSyncing(false);
    }
  };

  // Disconnect cleanup only begins after the active sync worker exits. Keep
  // every competing lifecycle action unavailable while the backend reports
  // this transitional state; the disconnect handler retries automatically.
  if (sync?.state === 'stopping') {
    return (
      <div>
        <div style={{ fontSize: '0.75rem', color: 'var(--color-warning)', marginBottom: 4 }}>
          Disconnect pending: waiting for the active sync to stop.
        </div>
        <div style={{ fontSize: '0.75rem', color: 'var(--color-text-tertiary)' }}>
          Indexed data will be cleaned up before this source disconnects.
        </div>
      </div>
    );
  }

  // Error state
  if (sync?.error) {
    return (
      <div>
        <div style={{ fontSize: '0.75rem', color: 'var(--color-error)', marginBottom: 4 }}>
          {sync.needs_sign_in ? sync.error : `Error: ${sync.error}`}
        </div>
        {!sync.needs_sign_in && <button
          onClick={handleSync}
          disabled={syncing || disabled}
          style={{
            fontSize: '0.75rem', whiteSpace: 'nowrap', flexShrink: 0, minHeight: 24, padding: '2px 10px',
            background: 'var(--color-accent)', color: 'var(--color-on-accent)',
            border: 'none', borderRadius: 3,
            cursor: syncing || disabled ? 'default' : 'pointer', fontWeight: 600,
            opacity: syncing || disabled ? 0.5 : 1,
          }}
        >{syncing ? 'Retrying...' : 'Retry sync'}</button>}
      </div>
    );
  }

  // Treat the SyncEngine's checkpointed items_synced as the source of
  // truth for "total indexed" — `chunks` from listConnectors counts
  // embedding chunks (often != source items) and the checkpoint is what
  // both the syncing and idle branches need to display consistently.
  const totalIndexed = sync?.items_synced ?? chunks;
  const itemsTotal = sync?.items_total ?? 0;
  const backlogRange = formatBacklogRange(sync?.oldest_item_date);
  // "Complete inbox" — the user has indexed everything reachable. Only
  // surface this label when idle (during a sync we always show how far
  // back we've gotten so far).
  const isComplete =
    totalIndexed > 0 && itemsTotal > 0 && totalIndexed >= itemsTotal;

  // Actively syncing — single status line + reassurance line.
  if (sync?.state === 'syncing' || syncing) {
    const rangeLabel = backlogRange;
    return (
      <div>
        <div style={{ fontSize: '0.75rem', color: 'var(--color-warning)', marginBottom: 4 }}>
          Indexed{' '}
          <span key={totalIndexed} className="sync-bump">
            {totalIndexed.toLocaleString()} {unitLabel}
          </span>{' '}
          {rangeLabel && (
            <span style={{ color: 'var(--color-text-tertiary)' }}>
              ({rangeLabel}){' '}
            </span>
          )}
          <span style={{ color: 'var(--color-text-tertiary)' }}>
            · Still indexing…
          </span>
        </div>
        <div style={{ fontSize: '0.75rem', color: 'var(--color-text-tertiary)' }}>
          Already searchable.
        </div>
      </div>
    );
  }

  // Idle — already has indexed items: show the corpus size + range or
  // "complete inbox" label, plus how long ago we last refreshed it.
  if (totalIndexed > 0) {
    const lastSyncLabel = formatTimeAgo(sync?.last_sync);
    const rangeLabel = isComplete
      ? 'everything'
      : backlogRange;
    return (
      <div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span style={{ fontSize: '0.75rem', color: 'var(--color-success)' }}>
            Indexed {totalIndexed.toLocaleString()} {unitLabel}
            {rangeLabel && (
              <span style={{ color: 'var(--color-text-tertiary)' }}>
                {' '}({rangeLabel})
              </span>
            )}
            {lastSyncLabel && (
              <span style={{ color: 'var(--color-text-tertiary)' }}>
                {' · '}Last synced {lastSyncLabel}
              </span>
            )}
          </span>
          <button
            onClick={handleSync}
            disabled={syncing || disabled}
            style={{
              fontSize: '0.75rem', whiteSpace: 'nowrap', flexShrink: 0, minHeight: 24, padding: '1px 6px',
              background: 'transparent',
              color: 'var(--color-text-tertiary)',
              border: '1px solid var(--color-border)',
              borderRadius: 3,
              cursor: syncing || disabled ? 'default' : 'pointer',
              opacity: syncing || disabled ? 0.5 : 1,
            }}
          >{syncing ? '...' : 'Re-sync'}</button>
        </div>
        {syncError && (
          <div style={{ fontSize: '0.75rem', color: 'var(--color-error)', marginTop: 4 }}>
            {syncError}
          </div>
        )}
      </div>
    );
  }

  // Connected but nothing ever ingested. Mirror the original copy.
  const hasSynced = sync?.last_sync != null;
  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <span style={{ fontSize: '0.75rem', color: 'var(--color-text-tertiary)' }}>
          {hasSynced
            ? `Synced, no ${unitLabel} found`
            : 'Connected, not synced yet'}
        </span>
        <button
          onClick={handleSync}
          disabled={syncing || disabled}
          style={{
            fontSize: '0.75rem', whiteSpace: 'nowrap', flexShrink: 0, minHeight: 24, padding: '2px 10px',
            background: 'var(--color-accent)', color: 'var(--color-on-accent)',
            border: 'none', borderRadius: 3,
            cursor: syncing || disabled ? 'default' : 'pointer', fontWeight: 600,
            opacity: syncing || disabled ? 0.5 : 1,
          }}
        >{syncing ? 'Syncing...' : hasSynced ? 'Re-sync' : 'Sync now'}</button>
      </div>
      {syncError && (
        <div style={{ fontSize: '0.75rem', color: 'var(--color-error)', marginTop: 4 }}>
          {syncError}
        </div>
      )}
    </div>
  );
}

function toCached(c: ConnectorInfo): CachedConnector {
  return {
    connector_id: c.connector_id,
    display_name: c.display_name,
    connected: c.connected,
    chunks: c.chunks ?? 0,
    auth_type: c.auth_type,
    available: c.available ?? true,
  };
}

/** Sources that can be added here. One in use is listed with the connected ones. */
export function addableSources(connectors: CachedConnector[]): CachedConnector[] {
  return connectors.filter((c) => !c.connected && c.available);
}

function DataSourcesSection() {
  const cachedConnectors = useAppStore((s) => s.cachedConnectors);
  const setCachedConnectors = useAppStore((s) => s.setCachedConnectors);
  const connectors = cachedConnectors ?? [];
  const [loadFailed, setLoadFailed] = useState(false);
  const [confirming, setConfirming] = useState<{ id: string; name: string } | null>(null);
  const isFirstLoad = cachedConnectors === null;
  const [syncStatuses, setSyncStatuses] = useState<Record<string, SyncStatus>>({});
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [disconnectingId, setDisconnectingId] = useState<string | null>(null);
  const [disconnectError, setDisconnectError] = useState<{ id: string; message: string } | null>(null);
  const disconnectAbortRef = useRef<AbortController | null>(null);

  const loadConnectors = useCallback(async () => {
    try {
      const list = await listConnectors();
      setCachedConnectors(list.map(toCached));
      setLoadFailed(false);
    } catch {
      // The periodic refresh will try again.
      setLoadFailed(true);
    }
  }, [setCachedConnectors]);

  // Poll sync status for connected sources
  const loadSyncStatuses = useCallback(async () => {
    const connected = connectors.filter((c) => c.connected);
    const statuses: Record<string, SyncStatus> = {};
    await Promise.all(
      connected.map(async (c) => {
        try {
          statuses[c.connector_id] = await getSyncStatus(c.connector_id);
        } catch { /* */ }
      }),
    );
    setSyncStatuses((prev) => ({ ...prev, ...statuses }));
  }, [connectors]);

  useEffect(() => {
    void loadConnectors();
    const interval = setInterval(() => void loadConnectors(), 10000);
    return () => clearInterval(interval);
  }, [loadConnectors]);

  useEffect(() => {
    if (connectors.some((c) => c.connected)) {
      loadSyncStatuses();
      const interval = setInterval(loadSyncStatuses, 5000);
      return () => clearInterval(interval);
    }
  }, [connectors, loadSyncStatuses]);

  const [connectingId, setConnectingId] = useState<string | null>(null);
  const [connectStage, setConnectStage] = useState<string>('');
  const [connectError, setConnectError] = useState<string>('');
  const [signIn, setSignIn] = useState<AbortController | null>(null);
  const cancelSignIn = signIn ? () => signIn.abort() : undefined;

  useEffect(() => () => disconnectAbortRef.current?.abort(), []);
  useEffect(() => () => signIn?.abort(), [signIn]);

  // The buttons used while connecting go away afterwards; keep the keyboard at that source.
  const lastConnecting = useRef<string | null>(null);
  useEffect(() => {
    const finished = connectingId === null ? lastConnecting.current : null;
    if (finished && document.activeElement === document.body) document.getElementById(`source-${finished}`)?.focus();
    lastConnecting.current = connectingId;
  }, [connectingId]);

  const toggleExpanded = (id: string) => {
    setConnectError('');
    setExpandedId(expandedId === id ? null : id);
  };

  const handleDisconnect = async (id: string) => {
    if (disconnectAbortRef.current || loading) return;
    const controller = new AbortController();
    disconnectAbortRef.current = controller;
    setDisconnectingId(id);
    setDisconnectError(null);
    try {
      await disconnectSourceUntilComplete(id, {
        signal: controller.signal,
        onPending: () => {
          setSyncStatuses((prev) => {
            const current = prev[id];
            return {
              ...prev,
              [id]: {
                state: 'stopping',
                items_synced: current?.items_synced ?? 0,
                items_total: current?.items_total ?? 0,
                new_items_synced: current?.new_items_synced ?? null,
                oldest_item_date: current?.oldest_item_date ?? null,
                last_sync: current?.last_sync ?? null,
                error: null,
              },
            };
          });
        },
      });
      setSyncStatuses((prev) => {
        const next = { ...prev };
        delete next[id];
        return next;
      });
      await loadConnectors();
    } catch (err) {
      if (!(err instanceof DOMException && err.name === 'AbortError')) {
        setDisconnectError({
          id,
          message: err instanceof Error ? err.message : 'Disconnect failed',
        });
      }
    } finally {
      if (disconnectAbortRef.current === controller) {
        disconnectAbortRef.current = null;
        setDisconnectingId(null);
      }
    }
  };

  const handleConnect = async (id: string, req: ConnectRequest | null) => {
    if (loading || disconnectAbortRef.current) return;
    setLoading(true);
    setConnectingId(id);
    setConnectStage('Connecting...');
    setConnectError('');
    try {
      const resp = req === null ? null : await connectSource(id, req);

      // OAuth connectors (Google Drive/Calendar/Contacts/Gmail/Tasks): pasting
      // a Client ID / Secret only registers the app credentials. The backend
      // returns `oauth_required` with the path to the in-process consent flow,
      // which is the only path that actually mints an access token (#512).
      if (req === null || resp?.status === 'oauth_required') {
        setConnectStage('Waiting for you to sign in...');
        const controller = new AbortController();
        setSignIn(controller);
        try {
          await startServerOAuth(id, resp?.oauth_start, controller.signal);
        } finally {
          setSignIn(null);
        }
      }

      setConnectStage('Authenticating...');

      // A local source has no sign-in to wait for: it works now or not at all.
      const local = connectors.some((c) => c.connector_id === id && c.auth_type === 'local');
      const updated = await waitUntilConnected(id, {
        attempts: local ? 1 : 20,
        onWaiting: (attempt) => setConnectStage(attempt < 5 ? 'Authenticating...' : 'Waiting for connection...'),
      });
      setCachedConnectors(updated.map(toCached));

      // Trigger sync
      setConnectStage('Syncing data...');
      try {
        await triggerSync(id);
      } catch { /* sync may already be running */ }

      // Close form after a brief moment
      await new Promise((r) => setTimeout(r, 1500));
      setExpandedId(null);
      loadConnectors();
      loadSyncStatuses();
    } catch (err: any) {
      let errorMsg = err instanceof SignInCancelled ? '' : err.message || 'Connection failed';
      if (id === 'gmail_imap' && (errorMsg.includes('auth') || errorMsg.includes('credentials') || errorMsg.includes('LOGIN'))) {
        errorMsg = 'Gmail rejected the login. Use a 16-character app password, not your normal password.';
      }
      setConnectError(errorMsg);
      setConnectStage('');
    } finally {
      setLoading(false);
      setConnectingId(null);
      setConnectStage('');
    }
  };

  // Merge the OAuth Gmail (`gmail`) and IMAP Gmail (`gmail_imap`) backend
  // connectors into a single user-facing Gmail card. IMAP is the default
  // flow (no Google Cloud setup needed); OAuth lives behind an "Advanced"
  // disclosure when the card is expanded. If both happen to be connected,
  // keep whichever has more indexed chunks so the active source still
  // surfaces its sync state.
  const unifiedConnectors = (() => {
    const gmail = connectors.find((c) => c.connector_id === 'gmail');
    const gmailImap = connectors.find((c) => c.connector_id === 'gmail_imap');
    if (!gmail || !gmailImap) return connectors;
    if (gmail.connected && !gmailImap.connected) {
      return connectors.filter((c) => c.connector_id !== 'gmail_imap');
    }
    if (gmailImap.connected && !gmail.connected) {
      return connectors.filter((c) => c.connector_id !== 'gmail');
    }
    if (gmail.connected && gmailImap.connected) {
      const dropId = gmail.chunks >= gmailImap.chunks ? 'gmail_imap' : 'gmail';
      return connectors.filter((c) => c.connector_id !== dropId);
    }
    // Neither connected — show only the IMAP card as the default flow.
    return connectors.filter((c) => c.connector_id !== 'gmail');
  })();

  const connected = unifiedConnectors.filter((c) => c.connected);
  const notConnectedBase = addableSources(unifiedConnectors);
  // Always show the upload card in the not-connected list (it has no backend connector)
  const uploadEntry = { connector_id: 'upload', display_name: 'Upload / Paste', connected: false, chunks: 0, auth_type: 'local', available: true };
  const notConnected = notConnectedBase.some((c) => c.connector_id === 'upload')
    ? notConnectedBase
    : [...notConnectedBase, uploadEntry];
  const connectorActionsBusy = loading || disconnectingId !== null;

  if (isFirstLoad && loadFailed) {
    return (
        <section className="dash-card" role="alert">
          <p className="dash-note">Could not load the data sources. <button type="button" className="dash-link" onClick={() => void loadConnectors()}>Try again</button></p>
        </section>
    );
  }

  if (isFirstLoad) {
    return (
      <div className="flex flex-col gap-5">
        <section>
          <div className="hud-label mb-2" style={{ color: 'var(--color-text-tertiary)' }}>
            Loading sources…
          </div>
          <div className="flex flex-col gap-2">
            {[0, 1, 2, 3].map((i) => (
              <div
                key={i}
                className="hud-panel data-skeleton"
                style={{
                  padding: '14px 18px',
                  height: 60,
                  opacity: 0.6 - i * 0.08,
                }}
              />
            ))}
          </div>
        </section>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      {confirming && (
        <ChatChangeDialog
          title={`Disconnect ${confirming.name}?`}
          description="This deletes its saved sign-in and everything Jarvis indexed from it. To use it again you will need to connect it and sync from the start."
          confirmLabel="Disconnect"
          onCancel={() => setConfirming(null)}
          onConfirm={() => { void handleDisconnect(confirming.id); setConfirming(null); }}
        />
      )}
      {/* Connected sources */}
      {connected.length > 0 && (
        <section>
          <div className="hud-label mb-2 flex items-center gap-2">
            <span style={{ display: 'inline-block', width: 6, height: 6, borderRadius: 999, background: 'var(--color-success)' }} />
            Connected · {connected.length}
          </div>
          <div className="flex flex-col gap-2">
          {connected.map((c) => {
            const meta = metaFor(c.connector_id);
            const unit = meta?.unitLabel || 'items';
            const sync = syncStatuses[c.connector_id];
            const hasError = !!sync?.error;
            const name = meta?.display_name ?? c.display_name;
            const isExpanded = expandedId === c.connector_id;
            const busy = connectorActionsBusy || sync?.state === 'syncing' || sync?.state === 'stopping';
            return (
              <div
                key={c.connector_id}
                className="hud-panel"
                style={{
                  borderColor: hasError
                    ? 'color-mix(in srgb, var(--color-error) 28%, transparent)'
                    : 'var(--color-border)',
                }}
              >
                <div style={{
                  padding: '14px 18px',
                  display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 14,
                }}>
                  <div style={{ flex: '1 1 220px', minWidth: 0 }}>
                    <div className="font-semibold" style={{ fontSize: '0.875rem', fontWeight: 600, color: 'var(--color-text)' }}>
                      {name}
                    </div>
                    <SyncStatusDisplay
                      chunks={c.chunks}
                      sync={sync}
                      unitLabel={unit}
                      connectorId={c.connector_id}
                      disabled={connectorActionsBusy}
                      onSyncTriggered={loadConnectors}
                    />
                    {disconnectError?.id === c.connector_id && (
                      <div style={{ fontSize: '0.75rem', color: 'var(--color-error)', marginTop: 4 }}>
                        Disconnect failed: {disconnectError.message}
                      </div>
                    )}
                  </div>
                  <div className="flex shrink-0 gap-2">
                  {hasSignIn(c.auth_type) && (
                    <button
                      id={`source-${c.connector_id}`}
                      type="button"
                      className="jarvis-button shrink-0"
                      aria-label={isExpanded ? `Close ${name} sign-in` : `Reconnect ${name}`}
                      aria-expanded={isExpanded}
                      onClick={() => toggleExpanded(c.connector_id)}
                      disabled={busy}
                    >
                      {isExpanded ? 'Close' : 'Reconnect'}
                    </button>
                  )}
                  <button
                    type="button"
                    className="jarvis-button shrink-0"
                    aria-label={`${sync?.state === 'stopping' ? 'Finish disconnecting' : 'Disconnect'} ${name}`}
                    onClick={() => (sync?.state === 'stopping'
                      ? void handleDisconnect(c.connector_id)
                      : setConfirming({ id: c.connector_id, name }))}
                    disabled={connectorActionsBusy}
                  >
                    {disconnectingId === c.connector_id
                      ? sync?.state === 'stopping' ? 'Cleaning up…' : 'Disconnecting…'
                      : sync?.state === 'stopping' ? 'Finish disconnect' : 'Disconnect'}
                  </button>
                  </div>
                </div>
                {isExpanded && hasSignIn(c.auth_type) && (
                  <div style={{ borderTop: '1px solid var(--color-border)', padding: 12 }}>
                    <ReconnectPanel
                      connectorId={c.connector_id}
                      displayName={name}
                      authType={c.auth_type}
                      loading={loading && connectingId === c.connector_id}
                      disabled={busy}
                      onConnect={(req) => handleConnect(c.connector_id, req)}
                      onSignIn={() => handleConnect(c.connector_id, null)}
                    />
                    {connectingId === c.connector_id && <ConnectProgress stage={connectStage} onCancel={cancelSignIn} />}
                    {connectError && connectingId === null && (
                      <div role="alert" style={{ fontSize: '0.75rem', color: 'var(--color-error)', marginTop: 6 }}>
                        {connectError}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
          </div>
        </section>
      )}

      {/* Not connected list */}
      {notConnected.length > 0 && (
        <section>
          <div className="hud-label mb-2 flex items-center gap-2">
            <span style={{ display: 'inline-block', width: 6, height: 6, borderRadius: 999, background: 'var(--color-text-tertiary)' }} />
            Available · {notConnected.length}
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          {notConnected.map((c) => {
            const meta = metaFor(c.connector_id);
            const isExpanded = expandedId === c.connector_id;

            return (
              <div
                key={c.connector_id}
                className="hud-panel"
                style={{
                  gridColumn: isExpanded ? '1 / -1' : undefined,
                  borderStyle: isExpanded ? 'solid' : 'dashed',
                }}
              >
                <button
                  id={`source-${c.connector_id}`}
                  type="button"
                  aria-expanded={isExpanded}
                  style={{
                    padding: '12px 14px', display: 'flex',
                    alignItems: 'center', gap: 12,
                    cursor: 'pointer',
                    width: '100%', textAlign: 'left', background: 'transparent', border: 'none', color: 'inherit', font: 'inherit',
                  }}
                  onClick={() => toggleExpanded(c.connector_id)}
                >
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div className="font-semibold" style={{ fontSize: '0.875rem', fontWeight: 600, color: 'var(--color-text)' }}>
                      {meta?.display_name ?? c.display_name}
                    </div>
                    <div style={{ fontSize: '0.75rem', color: 'var(--color-text-tertiary)', marginTop: 2 }}>
                      {meta?.description ?? CONNECTOR_DESCRIPTIONS[c.connector_id] ?? ''}
                    </div>
                  </div>
                  <span style={{ color: 'var(--color-text-secondary)', fontSize: '0.75rem', fontWeight: 500 }}>
                    {isExpanded ? '× Close' : '+ Add'}
                  </span>
                </button>

                {isExpanded && c.connector_id === 'upload' && (
                  <div style={{ borderTop: '1px solid var(--color-border)', padding: 12 }}>
                    <div style={{ fontSize: '0.75rem', color: 'var(--color-text-secondary)', marginBottom: 10 }}>
                      Accepts .txt, .md, .csv, .pdf, .docx and .pptx files.
                    </div>
                    <UploadForm onDone={loadConnectors} />
                  </div>
                )}

                {isExpanded && c.connector_id !== 'upload' && meta?.steps && (
                  <div style={{ borderTop: '1px solid var(--color-border)', padding: 12 }}>
                    <SetupSteps steps={meta.steps} />
                    {meta?.inputFields && (
                      <InlineConnectForm
                        fields={meta.inputFields}
                        loading={loading && connectingId === c.connector_id}
                        disabled={connectorActionsBusy}
                        onSubmit={(req) => handleConnect(c.connector_id, req)}
                      />
                    )}
                    {c.connector_id === 'gmail_imap' && (
                      <GmailOAuthAdvanced
                        loading={loading && connectingId === 'gmail'}
                        disabled={connectorActionsBusy}
                        onConnect={(req) => handleConnect('gmail', req)}
                      />
                    )}
                    {meta?.troubleshooting && (
                      <details className="mt-2">
                        <summary className="text-xs cursor-pointer" style={{ color: 'var(--color-text-tertiary)' }}>
                          Having trouble?
                        </summary>
                        <ul className="mt-1 space-y-1">
                          {meta.troubleshooting.map((tip: string, i: number) => (
                            <li key={i} className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
                              {tip}
                            </li>
                          ))}
                        </ul>
                      </details>
                    )}
                    {connectingId === c.connector_id && <ConnectProgress stage={connectStage} onCancel={cancelSignIn} />}
                    {/* Connection error */}
                    {connectError && connectingId === null && expandedId === c.connector_id && (
                      <div role="alert" style={{ fontSize: '0.75rem', color: 'var(--color-error)', marginTop: 6 }}>
                        {connectError}
                      </div>
                    )}
                  </div>
                )}

                {isExpanded && c.connector_id !== 'upload' && !meta?.steps && (
                  <div style={{ borderTop: '1px solid var(--color-border)', padding: 12 }}>
                    <GenericConnectPanel
                      connectorId={c.connector_id}
                      displayName={meta?.display_name ?? c.display_name}
                      authType={c.auth_type || 'oauth'}
                      loading={loading && connectingId === c.connector_id}
                      disabled={connectorActionsBusy}
                      onConnect={(req) => handleConnect(c.connector_id, req)}
                      onOAuthStart={() => handleConnect(c.connector_id, null)}
                    />
                    {connectingId === c.connector_id && <ConnectProgress stage={connectStage} onCancel={cancelSignIn} />}
                    {connectError && connectingId === null && expandedId === c.connector_id && (
                      <div role="alert" style={{ fontSize: '0.75rem', color: 'var(--color-error)', marginTop: 6 }}>
                        {connectError}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
          </div>
        </section>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Messaging channels section
// ---------------------------------------------------------------------------

// SendBlue wizard — simplified for standalone page
function MessagingSection({ agentId }: { agentId: string }) {
  const [bindings, setBindings] = useState<ChannelBinding[]>([]);
  const [setupType, setSetupType] = useState<string | null>(null);
  const [formValues, setFormValues] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(false);
  const [statuses, setStatuses] = useState<ChannelStatus[]>([]);
  const [error, setError] = useState('');
  const [removing, setRemoving] = useState<{ id: string; name: string } | null>(null);

  const loadStatuses = useCallback(() => {
    fetchChannelStatuses().then(setStatuses).catch(() => setStatuses([]));
  }, []);
  const loadBindings = useCallback(() => {
    fetchAgentChannels(agentId)
      .then((list) => { setBindings(list); setError(''); })
      .catch(() => setError('Could not load the messaging channels.'));
    loadStatuses();
  }, [agentId, loadStatuses]);

  useEffect(() => {
    const interval = setInterval(loadStatuses, 5000);
    return () => clearInterval(interval);
  }, [loadStatuses]);

  useEffect(() => { loadBindings(); }, [loadBindings]);

  const setField = (key: string, value: string) =>
    setFormValues((prev) => ({ ...prev, [key]: value }));

  const handleSetup = async (ch: MessagingChannelConfig) => {
    const missing = ch.fields.filter((f) => f.required && !formValues[f.key]?.trim());
    if (missing.length > 0) return;
    setLoading(true);
    setError('');
    try {
      const config: Record<string, string> = {};
      for (const f of ch.fields) {
        const v = formValues[f.key]?.trim();
        if (v) config[f.key] = v;
      }
      await bindAgentChannel(agentId, ch.type, config);
      setSetupType(null);
      setFormValues({});
      loadBindings();
    } catch (err) {
      setError(`Could not connect ${ch.name}. ${err instanceof Error ? err.message : ''}`.trim());
    } finally { setLoading(false); }
  };

  const handleRemove = async (bindingId: string) => {
    try {
      await unbindAgentChannel(agentId, bindingId);
      loadBindings();
    } catch {
      setError('Could not remove the channel. Try again.');
    }
  };

  const textMessages = bindings.find((b) => b.channel_type === 'sendblue');

  const inputStyle: React.CSSProperties = {
    width: '100%', padding: '6px 10px',
    background: 'var(--color-bg-secondary)',
    border: '1px solid var(--color-border)',
    borderRadius: 4, color: 'var(--color-text)',
    fontSize: '0.75rem', boxSizing: 'border-box',
  };

  return (
    <div>

      {removing && (
        <ChatChangeDialog
          title={`Remove ${removing.name}?`}
          description="This deletes its saved keys. To use it again you will need to enter them again."
          confirmLabel="Remove"
          onCancel={() => setRemoving(null)}
          onConfirm={() => { void handleRemove(removing.id); setRemoving(null); }}
        />
      )}
      {error && <p role="alert" className="text-sm mb-3" style={{ color: 'var(--color-error)' }}>{error}</p>}
      <TextMessagesCard
        agentId={agentId}
        binding={textMessages}
        paused={statuses.some((item) => item.binding_id === textMessages?.id && item.state === 'paused')}
        onChanged={loadBindings}
        onRemove={(id) => setRemoving({ id, name: 'iMessage and SMS' })}
      />

      {/* Other messaging channels */}
      {MESSAGING_CHANNELS.map((ch) => {
        const binding = bindings.find((b) => b.channel_type === ch.type);
        const cfg = (binding?.config || {}) as Record<string, unknown>;
        const live = describeChannel(statuses.find((item) => item.binding_id === binding?.id), ch.activeLabel(cfg));
        const isSetup = setupType === ch.type;
        const canConnect = ch.fields.every((f) => !f.required || formValues[f.key]?.trim());

        return (
          <div
            key={ch.type}
            style={{
              background: 'var(--color-bg-secondary)',
              border: binding ? '1px solid color-mix(in srgb, var(--color-success) 22%, transparent)' : '1px dashed var(--color-border)',
              borderRadius: 8, marginBottom: 10, overflow: 'hidden',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', padding: '12px 14px' }}>
              <span style={{ fontSize: '1.125rem', marginRight: 10 }}>{ch.icon}</span>
              <div style={{ flex: 1 }}>
                <div style={{ fontWeight: 600, fontSize: '0.8125rem' }}>{ch.name}</div>
                <div style={{
                  fontSize: '0.75rem',
                  color: !binding ? 'var(--color-text-secondary)' : live.ok ? 'var(--color-success)' : 'var(--color-warning)',
                }}>
                  {binding ? live.text : ch.description}
                </div>
              </div>
              {binding ? (
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span style={{
                    background: `color-mix(in srgb, var(--color-${live.ok ? 'success' : 'warning'}) 15%, transparent)`, color: `var(--color-${live.ok ? 'success' : 'warning'})`,
                    padding: '2px 8px', borderRadius: 10,
                    fontSize: '0.75rem', fontWeight: 600,
                  }}>{live.badge}</span>
                  <button
                    onClick={() => setRemoving({ id: binding.id, name: ch.name })}
                    style={{
                      fontSize: '0.75rem', minHeight: 24, padding: '2px 8px', background: 'transparent',
                      color: 'var(--color-text-secondary)',
                      border: '1px solid var(--color-border)',
                      borderRadius: 4, cursor: 'pointer',
                    }}
                  >Remove</button>
                </div>
              ) : (
                <button
                  onClick={() => { setSetupType(isSetup ? null : ch.type); setFormValues({}); }}
                  style={{
                    fontSize: '0.75rem', minHeight: 24, padding: '3px 12px', background: 'var(--color-accent)',
                    color: 'var(--color-on-accent)', border: 'none', borderRadius: 5,
                    cursor: 'pointer', fontWeight: 600,
                  }}
                >{isSetup ? 'Cancel' : 'Set Up'}</button>
              )}
            </div>

            {binding && (
              <div style={{
                borderTop: '1px solid var(--color-border)',
                padding: '10px 14px', background: 'var(--color-bg)',
              }}>
                <div style={{ fontSize: '0.75rem', color: 'var(--color-text-secondary)', display: 'flex', alignItems: 'flex-start', gap: 6 }}>
                  <span style={{ flexShrink: 0 }}>{'\u2192'}</span>
                  <span>{ch.howToUse(cfg)}</span>
                </div>
              </div>
            )}

            {isSetup && (
              <div style={{
                borderTop: '1px solid var(--color-border)',
                padding: 14, background: 'var(--color-bg)',
              }}>
                <div style={{
                  fontSize: '0.75rem', lineHeight: 1.5,
                  color: 'var(--color-text-secondary)',
                  marginBottom: 12, padding: '8px 10px',
                  background: 'var(--color-bg-secondary)',
                  borderRadius: 6,
                  borderLeft: '3px solid var(--color-accent)',
                }}>
                  {ch.setupSteps.map((s, i) => {
                    if (s.startsWith('COPYABLE:')) {
                      const text = s.slice(9);
                      return (
                        <div key={i} style={{ marginBottom: 6, marginTop: 4 }}>
                          <div style={{
                            position: 'relative',
                            background: 'var(--color-bg)',
                            border: '1px solid var(--color-border)',
                            borderRadius: 4, padding: '8px 10px',
                            fontSize: '0.75rem', fontFamily: 'monospace',
                            wordBreak: 'break-all', lineHeight: 1.4,
                            maxHeight: 80, overflowY: 'auto',
                          }}>
                            {text}
                            <button
                              onClick={() => { navigator.clipboard.writeText(text); }}
                              style={{
                                position: 'sticky', float: 'right', top: 0,
                                fontSize: '0.75rem', minHeight: 24, padding: '2px 8px',
                                background: 'var(--color-accent)', color: 'var(--color-on-accent)',
                                border: 'none', borderRadius: 3,
                                cursor: 'pointer', fontWeight: 600,
                              }}
                            >Copy</button>
                          </div>
                        </div>
                      );
                    }
                    return (
                      <div key={i} style={{ marginBottom: i < ch.setupSteps.length - 1 ? 4 : 0 }}>{s}</div>
                    );
                  })}
                </div>
                {ch.fields.map((field) => (
                  <div key={field.key} style={{ marginBottom: 8 }}>
                    <label htmlFor={`channel-${field.key}`} style={{
                      display: 'block', fontSize: '0.75rem',
                      color: 'var(--color-text-secondary)',
                      marginBottom: 3, fontWeight: 500,
                    }}>
                      {field.label}{field.required ? ' *' : ''}
                    </label>
                    <input
                      id={`channel-${field.key}`}
                      type={field.type || 'text'}
                      value={formValues[field.key] || ''}
                      onChange={(e) => setField(field.key, e.target.value)}
                      placeholder={field.placeholder}
                      style={inputStyle}
                    />
                  </div>
                ))}
                <button
                  onClick={() => handleSetup(ch)}
                  disabled={loading || !canConnect}
                  style={{
                    fontSize: '0.75rem', padding: '7px 20px', background: 'var(--color-accent)',
                    color: 'var(--color-on-accent)', border: 'none', borderRadius: 5,
                    cursor: 'pointer', fontWeight: 600,
                    opacity: loading || !canConnect ? 0.5 : 1, marginTop: 4,
                  }}
                >{loading ? 'Connecting...' : 'Connect'}</button>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Memory section
// ---------------------------------------------------------------------------

/** The files that could not be read, and why. */
export function SkippedFiles({ files }: { files: SkippedFile[] }) {
  if (files.length === 0) return null;
  return (
    <>
      <p className="mt-2" style={{ color: 'var(--color-warning)' }}>
        {files.length === 1 ? '1 file was skipped:' : `${files.length} files were skipped:`}
      </p>
      <ul className="mt-1 space-y-1 max-h-40 overflow-y-auto" tabIndex={0} aria-label="Skipped files" style={{ color: 'var(--color-text-secondary)' }}>
        {files.map(({ file, reason }) => <li key={file} className="break-words">{file}: {reason}</li>)}
      </ul>
    </>
  );
}

/** What an upload added, and which files were there already with the same text. */
export function uploadResult(added: number, unchanged: string[]): string {
  const same = unchanged.length
    ? `${unchanged.join(', ')} ${unchanged.length === 1 ? 'is' : 'are'} already there with the same text.`
    : '';
  if (!added) return same || 'Nothing to add';
  return `Added ${added} file${added !== 1 ? 's' : ''}${same && `. ${same}`}`;
}

const uploadedAt = (added: number) => new Date(added * 1000).toLocaleString(undefined, {
  day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit',
});

/** Files that have the name of a different file added before, and the title each got instead. */
export function KeptApartFiles({ files }: { files: KeptApartFile[] }) {
  if (files.length === 0) return null;
  return (
    <ul className="mt-2 space-y-2" aria-label="Files kept apart" style={{ color: 'var(--color-text-secondary)' }}>
      {files.map((kept) => <KeptApartFileRow key={kept.title} kept={kept} />)}
    </ul>
  );
}

/** Jarvis never drops the earlier file by itself: a bill has the name and most words of last month's. */
function KeptApartFileRow({ kept }: { kept: KeptApartFile }) {
  const [deleting, setDeleting] = useState('');
  const [deleted, setDeleted] = useState<string[]>([]);
  const [error, setError] = useState('');
  const earlier = kept.id ? kept.earlier ?? [] : [];

  const remove = async (old: EarlierUpload) => {
    if (!kept.id) return;
    setDeleting(old.id);
    setError('');
    try {
      await deleteEarlierUpload(kept.id, old.id);
      setDeleted((ids) => [...ids, old.id]);
    } catch (err) {
      setError(`${old.title} was not deleted. ${err instanceof Error ? err.message : 'Jarvis could not delete it'}.`);
    } finally {
      setDeleting('');
    }
  };

  return (
    <li className="break-words">
      {earlier.length > 0 && earlier.every((old) => deleted.includes(old.id))
        ? `This file is called ${kept.title}.`
        : `You already have a different ${kept.file}. Both are kept, and this one is called ${kept.title}.`}
      {earlier.some((old) => !deleted.includes(old.id)) && ' If it is a newer version of the same file, you can delete the earlier one:'}
      {earlier.length > 0 && (
        <ul className="mt-1">
          {earlier.map((old) => (
            <li key={old.id}>
              {deleted.includes(old.id) ? (
                <span className="block py-1">{old.title}, added {uploadedAt(old.added)}, was deleted.</span>
              ) : (
                <button
                  type="button"
                  onClick={() => void remove(old)}
                  disabled={deleting !== ''}
                  className="min-h-11 text-left underline cursor-pointer hover:opacity-80 active:opacity-60 disabled:cursor-not-allowed disabled:opacity-60 disabled:no-underline"
                  style={{ color: 'var(--color-accent)' }}
                >
                  {deleting === old.id ? `Deleting ${old.title}...` : `Delete ${old.title}, added ${uploadedAt(old.added)}`}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {error && <p role="alert" style={{ color: 'var(--color-error)' }}>{error}</p>}
    </li>
  );
}

/** What indexing a folder added, and which of its files could not be read. */
export function IndexResult({ entries, skipped }: { entries: number; skipped: SkippedFile[] }) {
  return (
    <div className="text-xs mt-2">
      <p className="font-medium" style={{ color: entries ? 'var(--color-success)' : 'var(--color-warning)' }}>
        {entries ? `Indexed ${entries} entr${entries === 1 ? 'y' : 'ies'}` : 'Nothing was indexed. No readable text was found.'}
      </p>
      <SkippedFiles files={skipped} />
    </div>
  );
}

function MemorySection() {
  const [stats, setStats] = useState<MemoryStats | null>(null);
  const [statsError, setStatsError] = useState('');

  // Search
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<MemorySearchResult[]>([]);
  const [searching, setSearching] = useState(false);
  const [searchDone, setSearchDone] = useState(false);
  const [searchFailed, setSearchFailed] = useState(false);

  // Index
  const [indexPath, setIndexPath] = useState('');
  const [indexing, setIndexing] = useState(false);
  const [indexResult, setIndexResult] = useState<{ entries: number; skipped: SkippedFile[] } | null>(null);
  const [indexError, setIndexError] = useState('');

  // Store
  const [storeContent, setStoreContent] = useState('');
  const [storing, setStoring] = useState(false);
  const [storeResult, setStoreResult] = useState('');
  const [storeError, setStoreError] = useState('');

  const statsInterval = useRef<ReturnType<typeof setInterval> | null>(null);

  const loadStats = useCallback(() => {
    getMemoryStats()
      .then((s) => { setStats(s); setStatsError(''); })
      .catch((error: unknown) => {
        setStats(null);
        setStatsError(error instanceof Error && error.message ? error.message : 'Memory is not responding');
      });
  }, []);

  useEffect(() => {
    loadStats();
    statsInterval.current = setInterval(loadStats, 10000);
    return () => { if (statsInterval.current) clearInterval(statsInterval.current); };
  }, [loadStats]);

  const handleSearch = async () => {
    if (!searchQuery.trim()) return;
    setSearching(true);
    setSearchDone(false);
    setSearchFailed(false);
    try {
      const results = await searchMemory(searchQuery.trim());
      setSearchResults(results || []);
      setSearchDone(true);
    } catch {
      setSearchResults([]);
      setSearchFailed(true);
    } finally {
      setSearching(false);
    }
  };

  const handleIndex = async () => {
    if (!indexPath.trim()) return;
    setIndexing(true);
    setIndexResult(null);
    setIndexError('');
    try {
      const res = await indexMemoryPath(indexPath.trim());
      setIndexResult({ entries: res.chunks_indexed, skipped: res.skipped });
      setIndexPath('');
      loadStats();
    } catch (err: any) {
      setIndexError(err.message || 'Indexing failed');
    } finally {
      setIndexing(false);
    }
  };

  const handleStore = async () => {
    if (!storeContent.trim()) return;
    setStoring(true);
    setStoreResult('');
    setStoreError('');
    try {
      await storeMemory(storeContent.trim());
      setStoreResult('Stored');
      setStoreContent('');
      loadStats();
    } catch (err: any) {
      setStoreError(err.message || 'Could not store the text');
    } finally {
      setStoring(false);
    }
  };

  return (
    <div className="space-y-4">
      {/* Stats overview */}
      <div
        className="rounded-xl p-5 relative overflow-hidden"
        style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
      >
        {/* Subtle gradient accent along top edge */}
        <div className="absolute top-0 left-0 right-0 h-[2px]" style={{
          background: 'linear-gradient(90deg, var(--color-accent), var(--color-accent), transparent)',
        }} />
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-lg flex items-center justify-center" style={{
              background: 'var(--color-accent-subtle)',
            }}>
              <Brain size={18} style={{ color: 'var(--color-accent)' }} />
            </div>
            <div className="min-w-0">
              <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>Memory</h2>
              {statsError ? (
                <div className="mt-0.5">
                  <p role="alert" className="text-xs break-words" style={{ color: 'var(--color-error)' }}>{statsError}</p>
                  <button
                    type="button"
                    onClick={loadStats}
                    aria-label="Retry loading memory"
                    className="text-xs underline cursor-pointer mt-1"
                    style={{ color: 'var(--color-accent)' }}
                  >
                    Retry
                  </button>
                </div>
              ) : stats ? (
                <div className="flex items-center gap-2 mt-0.5">
                  <span className="w-1.5 h-1.5 rounded-full" style={{
                    background: stats.entries > 0 ? 'var(--color-success)' : 'var(--color-text-tertiary)',
                  }} />
                  <span className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>
                    {stats.backend} &middot; {stats.entries.toLocaleString()} {stats.entries === 1 ? 'entry' : 'entries'}
                  </span>
                </div>
              ) : (
                <p className="text-xs mt-0.5" style={{ color: 'var(--color-text-tertiary)' }}>Connecting...</p>
              )}
            </div>
          </div>
          {stats && stats.entries > 0 && (
            <div className="text-right">
              <div className="text-lg font-bold tabular-nums" style={{ color: 'var(--color-text)' }}>
                {stats.entries.toLocaleString()}
              </div>
              <div className="text-xs uppercase tracking-wider" style={{ color: 'var(--color-text-tertiary)' }}>
                indexed
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Search */}
      <div
        className="rounded-xl p-5"
        style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
      >
        <div className="flex items-center gap-2 mb-3">
          <Search size={14} style={{ color: 'var(--color-accent)' }} />
          <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>Search Memory</h2>
        </div>
        <div className="flex gap-2">
          <div className="flex-1 relative">
            <input
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') handleSearch(); }}
              placeholder="Search memory" aria-label="Search memory"
              className="w-full text-sm px-3 py-2 rounded-lg outline-none transition-colors"
              style={{
                background: 'var(--color-bg)',
                border: '1px solid var(--color-border)',
                color: 'var(--color-text)',
              }}
            />
          </div>
          <button
            onClick={handleSearch}
            disabled={searching || !searchQuery.trim()}
            className="flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-medium transition-all cursor-pointer whitespace-nowrap"
            style={{
              background: searching || !searchQuery.trim() ? 'var(--color-bg-tertiary)' : 'var(--color-accent)',
              color: searching || !searchQuery.trim() ? 'var(--color-text-tertiary)' : 'var(--color-on-accent)',
              opacity: searching || !searchQuery.trim() ? 0.6 : 1,
            }}
          >
            {searching ? <Loader2 size={13} className="animate-spin" /> : <Search size={13} />}
            {searching ? 'Searching' : 'Search'}
          </button>
        </div>

        {/* Results */}
        {searchFailed && <p role="alert" className="text-xs mt-3" style={{ color: 'var(--color-error)' }}>Could not search memory. Try again.</p>}
        {searchDone && searchResults.length === 0 && (
          <div className="flex flex-col items-center py-6 gap-2">
            <Search size={20} style={{ color: 'var(--color-text-tertiary)', opacity: 0.4 }} />
            <p className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>No matches</p>
          </div>
        )}
        {searchResults.length > 0 && (
          <div className="mt-3 space-y-2">
            {searchResults.map((r, i) => (
              <div
                key={i}
                className="rounded-lg p-3 transition-colors"
                style={{
                  background: 'var(--color-bg)',
                  border: '1px solid var(--color-border)',
                }}
              >
                <p className="text-xs leading-relaxed" style={{ color: 'var(--color-text)' }}>
                  {r.content.length > 250 ? r.content.slice(0, 250) + '...' : r.content}
                </p>
                <div className="flex items-center gap-3 mt-2">
                  <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-xs font-medium" style={{
                    background: r.score > 0.5
                      ? 'color-mix(in srgb, var(--color-success) 12%, transparent)'
                      : r.score > 0.2
                        ? 'var(--color-accent-amber-subtle)'
                        : 'var(--color-bg-tertiary)',
                    color: r.score > 0.5
                      ? 'var(--color-success)'
                      : r.score > 0.2
                        ? 'var(--color-warning)'
                        : 'var(--color-text-tertiary)',
                  }}>
                    {(r.score * 100).toFixed(0)}% match
                  </span>
                  {r.metadata?.source != null && (
                    <span className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
                      {String(r.metadata.source)}
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Add to Memory — two-column grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {/* Index folder */}
        <div
          className="rounded-xl p-5"
          style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
        >
          <div className="flex items-center gap-2 mb-3">
            <FolderOpen size={14} style={{ color: 'var(--color-accent)' }} />
            <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>Index Folder</h2>
          </div>
          <div className="flex gap-2 mb-2">
            <input
              value={indexPath}
              onChange={(e) => setIndexPath(e.target.value)}
              placeholder="C:\Users\you\Documents\notes" aria-label="Folder"
              className="flex-1 text-sm px-3 py-2 rounded-lg outline-none"
              style={{
                background: 'var(--color-bg)',
                border: '1px solid var(--color-border)',
                color: 'var(--color-text)',
              }}
            />
          </div>
          <button
            onClick={handleIndex}
            disabled={indexing || !indexPath.trim()}
            className="w-full flex items-center justify-center gap-1.5 py-2 rounded-lg text-sm font-medium cursor-pointer transition-all"
            style={{
              background: indexing || !indexPath.trim() ? 'var(--color-bg-tertiary)' : 'var(--color-accent)',
              color: indexing || !indexPath.trim() ? 'var(--color-text-tertiary)' : 'var(--color-on-accent)',
              opacity: indexing || !indexPath.trim() ? 0.6 : 1,
            }}
          >
            {indexing && <Loader2 size={13} className="animate-spin" />}
            {indexing ? 'Indexing files...' : 'Index'}
          </button>
          <div role="status">{indexResult && <IndexResult {...indexResult} />}</div>
          {indexError && (
            <p role="alert" className="text-xs mt-2 font-medium" style={{ color: 'var(--color-error)' }}>{indexError}</p>
          )}
        </div>

        {/* Paste content */}
        <div
          className="rounded-xl p-5"
          style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
        >
          <div className="flex items-center gap-2 mb-3">
            <FileText size={14} style={{ color: 'var(--color-accent)' }} />
            <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>Store Text</h2>
          </div>
          <textarea
            value={storeContent}
            onChange={(e) => setStoreContent(e.target.value)}
            placeholder="Paste or type text" aria-label="Text to store"
            rows={4}
            className="w-full text-sm px-3 py-2 rounded-lg outline-none resize-y"
            style={{
              background: 'var(--color-bg)',
              border: '1px solid var(--color-border)',
              color: 'var(--color-text)',
              fontFamily: 'inherit',
              minHeight: 80,
              marginBottom: 8,
            }}
          />
          <button
            onClick={handleStore}
            disabled={storing || !storeContent.trim()}
            className="w-full flex items-center justify-center gap-1.5 py-2 rounded-lg text-sm font-medium cursor-pointer transition-all"
            style={{
              background: storing || !storeContent.trim() ? 'var(--color-bg-tertiary)' : 'var(--color-accent)',
              color: storing || !storeContent.trim() ? 'var(--color-text-tertiary)' : 'var(--color-on-accent)',
              opacity: storing || !storeContent.trim() ? 0.6 : 1,
            }}
          >
            {storing && <Loader2 size={13} className="animate-spin" />}
            {storing ? 'Storing...' : 'Store'}
          </button>
          {storeResult && (
            <p className="text-xs mt-2 font-medium" style={{ color: 'var(--color-success)' }}>{storeResult}</p>
          )}
          {storeError && (
            <p className="text-xs mt-2 font-medium" style={{ color: 'var(--color-error)' }}>{storeError}</p>
          )}
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------

export function DataSourcesPage() {
  const [agents, setAgents] = useState<ManagedAgent[]>([]);
  const [params, setParams] = useSearchParams();
  const requestedTab = params.get('tab');
  const activeTab = requestedTab === 'messaging' || requestedTab === 'memory' ? requestedTab : 'sources';
  const [creatingAgent, setCreatingAgent] = useState(false);
  const [agentLoad, setAgentLoad] = useState<'loading' | 'ready' | 'error'>('loading');
  const [agentError, setAgentError] = useState('');
  const [selectedAgent, setSelectedAgent] = useState('');
  const requestId = useRef(0);
  const creating = useRef(false);

  const loadAgents = useCallback(() => {
    const id = ++requestId.current;
    setAgentLoad('loading');
    setAgentError('');
    fetchManagedAgents().then((list) => {
      if (id !== requestId.current) return;
      setAgents(list);
      const requested = new URLSearchParams(window.location.search).get('agent');
      setSelectedAgent((current) => list.some((a) => a.id === requested) ? requested! : list.some((a) => a.id === current) ? current : list[0]?.id ?? '');
      setAgentLoad('ready');
    }).catch(() => {
      if (id !== requestId.current) return;
      setAgentLoad('error');
      setAgentError('Could not load assistants. Check the server and try again.');
    });
  }, []);

  useEffect(() => { loadAgents(); return () => { ++requestId.current; }; }, [loadAgents]);

  const createAssistant = async () => {
    if (creating.current) return;
    creating.current = true;
    setCreatingAgent(true);
    setAgentError('');
    try {
      const agent = await createManagedAgent({
        name: "My Assistant",
        template_id: "personal_deep_research",
      });
      setAgents((prev) => [...prev, agent]);
      setSelectedAgent(agent.id);
    } catch {
      setAgentError('Could not create the assistant. Please try again.');
    } finally {
      creating.current = false;
      setCreatingAgent(false);
    }
  };

  const tabs = [
    { id: 'sources' as const, label: 'Data Sources', icon: Database },
    { id: 'messaging' as const, label: 'Messaging Channels', icon: MessageSquare },
    { id: 'memory' as const, label: 'Memory', icon: Brain },
  ];

  return (
    <div className="dash">
      <div className="dash-inner">
      <header>
        <h1>Data Sources</h1>
      </header>

      <div
        role="tablist"
        aria-label="Data sources sections"
        className="flex gap-1"
        style={{ borderBottom: '1px solid var(--color-border)' }}
        onKeyDown={handleTabListKeys}
      >
        {tabs.map((tab) => {
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              role="tab"
              aria-selected={isActive}
              tabIndex={isActive ? 0 : -1}
              onClick={() => setParams(tab.id === 'sources' ? {} : { tab: tab.id })}
              className="relative px-4 py-2.5 text-sm transition-colors cursor-pointer"
              style={{
                color: isActive ? 'var(--color-text)' : 'var(--color-text-secondary)',
                fontWeight: isActive ? 600 : 400,
              }}
            >
              {tab.label}
              {isActive && (
                <motion.span
                  layoutId="data-sources-tab-indicator"
                  className="absolute left-0 right-0 -bottom-px h-[2px]"
                  style={{ background: 'var(--color-text)' }}
                  transition={{ type: 'spring', stiffness: 380, damping: 30 }}
                />
              )}
            </button>
          );
        })}
      </div>

      <div>
        {activeTab === 'sources' && <DataSourcesSection />}
        {activeTab === 'messaging' && <div className="flex flex-col gap-4">
          {agentLoad === 'loading' && <p role="status">Loading assistants...</p>}
          {agentError && <p role="alert">{agentError} {agentLoad === 'error' && <button className="underline cursor-pointer" onClick={loadAgents}>Retry</button>}</p>}
          {agentLoad === 'ready' && (selectedAgent ? <>
            <label className="flex flex-wrap items-center gap-2 text-sm">Assistant for messaging
              <select value={selectedAgent} onChange={(event) => setSelectedAgent(event.target.value)} className="jarvis-field max-w-full">
                {agents.map((agent) => <option key={agent.id} value={agent.id}>{agent.name}</option>)}
              </select>
            </label>
            <MessagingSection key={selectedAgent} agentId={selectedAgent} />
          </> : <div><p>No assistants yet. Create one to connect a messaging channel.</p>
            <button disabled={creatingAgent} onClick={() => void createAssistant()} className="mt-2 px-3 py-2 rounded-lg border border-[var(--color-border)] cursor-pointer">
              {creatingAgent ? 'Creating...' : 'Create assistant'}
            </button></div>)}
        </div>}
        {activeTab === 'memory' && <MemorySection />}
      </div>
      </div>
    </div>
  );
}

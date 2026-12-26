import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import {
  crispScale,
  DEFAULT_SPRITE_SCALE,
  MAX_SPRITE_SCALE,
  MIN_SPRITE_SCALE,
  SPRITE_SCALE_STEP,
  type LyricsSettings,
  type ProviderId,
  type SecretStatus,
  type Settings,
  type StartpageStatus,
} from '@shared/types';
import type { LyricsLook } from '@shared/lyricsLook';
import { TRANSLATE_LANGUAGES } from '@shared/translate';
import type { MusicSettings } from '@shared/music';
import { MusicSection } from './MusicSettings';
import { LyricsBar, LyricsSettings as LyricsSection } from './LyricsSettings';
import { Choice, Slider } from './SettingsControls';

const PROVIDERS: { id: ProviderId; label: string; note?: string }[] = [
  { id: 'jarvis', label: 'Jarvis (local)' },
  { id: 'ollama', label: 'Ollama (local)' },
  {
    id: 'gemini',
    label: 'Gemini API',
    note: 'Use the paid tier; the free tier is human reviewed.',
  },
  {
    id: 'claude',
    label: 'Claude API',
    note: 'Sent to Anthropic, not visible on your other devices.',
  },
];

function message(e: unknown): string {
  const text = e instanceof Error ? e.message : String(e);
  // IPC errors arrive as "Error invoking remote method 'x': Error: message".
  return text.replace(/^Error invoking remote method '[^']+': (?:\w*Error: )?/, '');
}

const SECTIONS = [
  { id: 'koi', label: 'Koi' },
  { id: 'music', label: 'Music' },
  { id: 'lyrics', label: 'Lyrics' },
  { id: 'jarvis', label: 'Jarvis' },
] as const;

type SectionId = (typeof SECTIONS)[number]['id'];

/** How often to see whether Jarvis is running while settings are open. */
const JARVIS_CHECK_MS = 4000;

/** The panel is drawn afresh each time it opens; it opens where the user left it. */
let lastSection: SectionId = 'koi';

const SECTION_ICONS: Record<SectionId, ReactNode> = {
  koi: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M9 9.5v1m6-1v1M8.5 14.5c1 1.3 2.1 2 3.5 2s2.5-.7 3.5-2" />
    </>
  ),
  music: (
    <>
      <path d="M9 18V6l11-2v12M9 9l11-2" />
      <ellipse cx="6" cy="18" rx="3" ry="2" />
      <ellipse cx="17" cy="16" rx="3" ry="2" />
    </>
  ),
  lyrics: (
    <>
      <rect x="3" y="5" width="18" height="14" rx="3" />
      <path d="M7 11h3m4 0h3M7 15h10" />
    </>
  ),
  jarvis: (
    <>
      <path d="M9 3a3 3 0 0 0-3 3 3 3 0 0 0-2 5 3 3 0 0 0 2 5 3 3 0 0 0 6 1V7a3 3 0 0 0-3-4Z" />
      <path d="M15 3a3 3 0 0 1 3 3 3 3 0 0 1 2 5 3 3 0 0 1-2 5 3 3 0 0 1-6 1M7 9c2 0 3 1 3 3m7-3c-2 0-3 1-3 3" />
    </>
  ),
};

function SectionIcon({ id }: { id: SectionId }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {SECTION_ICONS[id]}
    </svg>
  );
}

/** Text fields save when the user leaves them or presses Enter. */
function SettingsTextInput({
  value,
  onCommit,
  placeholder,
  address = false,
  autoFocus = false,
}: {
  value: string;
  onCommit: (value: string) => void;
  placeholder?: string;
  address?: boolean;
  autoFocus?: boolean;
}) {
  const [draft, setDraft] = useState(value);
  const [error, setError] = useState('');
  const errorId = useId();
  useEffect(() => {
    setDraft(value);
    setError('');
  }, [value]);
  const commit = () => {
    if (draft === value) return;
    const next = draft.trim();
    if (address) {
      try {
        if (!['http:', 'https:'].includes(new URL(next).protocol)) throw new Error();
      } catch {
        setError('Enter a full http or https address.');
        return;
      }
    }
    setError('');
    setDraft(next);
    if (next !== value) onCommit(next);
  };
  return (
    <>
      <input
        value={draft}
        autoFocus={autoFocus}
        placeholder={placeholder}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errorId : undefined}
        onChange={(e) => {
          setDraft(e.target.value);
          setError('');
        }}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === 'Enter') e.currentTarget.blur();
        }}
      />
      {error && (
        <small id={errorId} className="settings-field-error" role="alert">
          {error}
        </small>
      )}
    </>
  );
}

/** Stands for a name typed by hand; no model is called this. */
const OTHER_MODEL = '\n';

/** The models on offer, with room for one that is not listed. */
function ModelPicker({
  value,
  models,
  none,
  onPick,
}: {
  value: string;
  models: string[];
  /** What picking no model means; without it a model is always named. */
  none?: string | undefined;
  onPick: (value: string) => void;
}) {
  const [typing, setTyping] = useState(false);
  const names = value && !models.includes(value) ? [value, ...models] : models;
  return (
    <div className="row">
      <label className="field-label">
        <span>Model</span>
        <select
          value={typing ? OTHER_MODEL : value}
          onChange={(e) => {
            const other = e.target.value === OTHER_MODEL;
            setTyping(other);
            if (!other) onPick(e.target.value);
          }}
        >
          {(none !== undefined || !value) && <option value="">{none ?? 'Pick a model'}</option>}
          {names.map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
          <option value={OTHER_MODEL}>Another model…</option>
        </select>
      </label>
      {typing && (
        <label className="field-label">
          <span>Model name</span>
          <SettingsTextInput
            autoFocus
            value=""
            placeholder="As the model is named, such as qwen3:8b"
            onCommit={(name) => {
              setTyping(false);
              onPick(name);
            }}
          />
        </label>
      )}
    </div>
  );
}

export function SettingsPanel({
  onClose,
  onReady,
  onTheme,
}: {
  /** `refocus` gives the keyboard back to her; a click elsewhere leaves it where it went. */
  onClose: (refocus: boolean) => void;
  /** The panel is drawn with its settings, so its window can show. */
  onReady: () => void;
  onTheme: (theme: Settings['theme']) => void;
}) {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [secrets, setSecrets] = useState<SecretStatus>({
    jarvis: false,
    gemini: false,
    claude: false,
  });
  const [models, setModels] = useState<string[]>([]);
  const [keyDraft, setKeyDraft] = useState('');
  const [jarvisUp, setJarvisUp] = useState<boolean | null>(null);
  /** The address and key of Jarvis are open: rarely needed, except when it cannot be reached. */
  const [connection, setConnection] = useState(false);
  const [startpage, setStartpage] = useState<StartpageStatus | null>(null);
  const [startpageProblem, setStartpageProblem] = useState('');
  const [code, setCode] = useState('');
  const [emailDraft, setEmailDraft] = useState('');
  const [awaitingSignIn, setAwaitingSignIn] = useState(false);
  const [note, setNote] = useState('');
  const [noteKind, setNoteKind] = useState<'success' | 'error'>('error');
  const [section, setSection] = useState<SectionId>(lastSection);
  const [loadError, setLoadError] = useState('');
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [saveStatus, setSaveStatus] = useState<'auto' | 'saving' | 'saved' | 'error'>('auto');
  const [busy, setBusy] = useState(false);
  const volumeTimer = useRef<number | undefined>(undefined);
  const pendingVolume = useRef<number | null>(null);
  /** The volume on its way to Jarvis while the slider moves, one at a time. */
  const sounding = useRef<Promise<void> | null>(null);
  const pendingOffset = useRef<number | null>(null);
  const deferredWrites = useRef(new Set<Promise<boolean>>());
  const closing = useRef(false);
  const closeWithFlush = useRef(onClose);
  const musicSnapshot = useRef<{ volume: number; defaultQuery: string } | null>(null);
  const [shortcut, setShortcut] = useState('');
  const [lyrics, setLyrics] = useState<LyricsSettings | null>(null);
  const [lyricsProblem, setLyricsProblem] = useState('');
  const offsetTimer = useRef<number | undefined>(undefined);

  // Lyrics settings live in Jarvis. "Show" also changes from her menu, the tray and chat.
  const loadLyrics = () => {
    setLyricsProblem('');
    window.buddy.lyrics.settings().then(setLyrics, (e: unknown) => setLyricsProblem(message(e)));
  };
  useEffect(() => {
    loadLyrics();
    return window.buddy.lyrics.onView((v) =>
      setLyrics((cur) =>
        // The settings' preview song always shows; it says nothing about the setting.
        cur && v.connection === 'live' && v.track?.source !== 'preview' && cur.show !== v.show
          ? { ...cur, show: v.show }
          : cur,
      ),
    );
  }, []);

  useEffect(() => {
    void window.buddy.shortcut().then(setShortcut);
    // Her size can also change from her right-click menu or Ctrl+scroll; keep the slider in step.
    return window.buddy.onSettings((s) =>
      setSettings((cur) => (cur ? { ...cur, spriteScale: s.spriteScale } : cur)),
    );
  }, []);

  useEffect(() => {
    let active = true;
    setLoadError('');
    void window.buddy.getSettings().then(
      (s) => {
        if (active) {
          musicSnapshot.current ??= { volume: s.musicVolume, defaultQuery: s.defaultMusicQuery };
          setSettings(s);
          setEmailDraft(s.startpageEmail);
        }
      },
      (e: unknown) => {
        if (active) setLoadError(message(e));
      },
    );
    void window.buddy
      .secretStatus()
      .then(setSecrets)
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [loadAttempt]);

  // Music settings live in Jarvis. Refresh them when the section opens.
  useEffect(() => {
    if (section !== 'music' || !settings || !jarvisUp) return;
    let active = true;
    void window.buddy.music.status().then(
      (music) => {
        if (active) {
          musicSnapshot.current = music;
          setSettings((s) =>
            s
              ? {
                  ...s,
                  musicVolume: music.volume,
                  defaultMusicQuery: music.defaultQuery,
                }
              : s,
          );
        }
      },
      (e: unknown) => {
        if (active) {
          setNoteKind('error');
          setNote(message(e));
        }
      },
    );
    return () => {
      active = false;
    };
    // The local settings are ready before a section can be opened.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [section, settings !== null, jarvisUp]);

  // Music, lyrics, translation and the start page all need Jarvis, so whichever section is
  // open, the panel says when it is not there and notices when it is back.
  const jarvisUrl = settings?.jarvisUrl;
  useEffect(() => {
    if (!jarvisUrl) return;
    let active = true;
    let timer: number | undefined;
    setJarvisUp(null);
    const look = () =>
      void window.buddy.jarvis
        .isRunning()
        .catch(() => false)
        .then((running) => {
          if (!active) return;
          setJarvisUp(running);
          timer = window.setTimeout(look, JARVIS_CHECK_MS);
        });
    look();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [jarvisUrl]);

  // Settings kept in Jarvis could not be read while it was away.
  const wasUp = useRef<boolean | null>(null);
  useEffect(() => {
    if (jarvisUp && wasUp.current === false) loadLyrics();
    if (jarvisUp !== null) wasUp.current = jarvisUp;
  }, [jarvisUp]);

  // The sign-in can finish in the browser, so keep asking until it shows up.
  useEffect(() => {
    if ((section !== 'jarvis' && !awaitingSignIn) || !jarvisUp) return;
    let stop = false;
    const refresh = () =>
      window.buddy.startpage
        .status()
        .then((s) => {
          if (!stop) {
            setStartpage(s);
            setStartpageProblem('');
            if (s.signedIn) setAwaitingSignIn(false);
          }
        })
        .catch((e: unknown) => {
          if (!stop) {
            setStartpage(null);
            setStartpageProblem(message(e));
          }
        });
    void refresh();
    const timer = window.setInterval(() => {
      if (!startpage?.signedIn) void refresh();
    }, 3000);
    return () => {
      stop = true;
      window.clearInterval(timer);
    };
  }, [section, awaitingSignIn, startpage?.signedIn, jarvisUp]);

  const provider = settings?.provider ?? 'jarvis';

  useEffect(() => {
    setModels([]);
    if (!settings || section !== 'jarvis') return;
    if (provider === 'jarvis' && !jarvisUp) return;
    if ((provider === 'gemini' || provider === 'claude') && !secrets[provider]) return;
    let active = true;
    window.buddy
      .listModels(provider)
      .then((list) => {
        if (active) setModels(list);
      })
      .catch((e: unknown) => {
        if (!active) return;
        setNoteKind('error');
        setNote(message(e));
        if (provider === 'jarvis') setConnection(true);
      });
    return () => {
      active = false;
    };
    // Only re-list when the provider or its key changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [provider, secrets, settings !== null, section, jarvisUp]);

  // "Saved" says so for a moment, then leaves the title bar quiet again.
  useEffect(() => {
    if (saveStatus !== 'saved') return;
    const timer = window.setTimeout(() => setSaveStatus('auto'), 2500);
    return () => window.clearTimeout(timer);
  }, [saveStatus]);

  // Good news leaves by itself; a problem stays until the next action.
  useEffect(() => {
    if (!note || noteKind !== 'success' || awaitingSignIn) return;
    const timer = window.setTimeout(() => setNote(''), 5000);
    return () => window.clearTimeout(timer);
  }, [note, noteKind, awaitingSignIn]);

  const loaded = settings !== null;
  const ready = useRef(onReady);
  ready.current = onReady;
  useEffect(() => {
    if (loaded || loadError) ready.current();
  }, [loaded, loadError]);

  // A click anywhere but the panel or her closes the panel, like a menu, and so
  // does Escape. It stays open while a key or sign-in code is being fetched
  // from another window, or that window's click would throw the work away.
  const keepOpen = useRef(false);
  keepOpen.current = keyDraft !== '' || code !== '' || (awaitingSignIn && !startpage?.signedIn);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const onBlur = () => {
      const active = document.activeElement;
      const pasting = active instanceof HTMLElement && active.dataset['pasteTarget'] !== undefined;
      if (!keepOpen.current && !pasting) closeWithFlush.current(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
        closeWithFlush.current(true);
      }
    };
    // The main process reports the blur once it knows where the focus went
    // (staying with her keeps the panel open).
    const offBlur = window.buddy.onWindowBlur(onBlur);
    window.addEventListener('keydown', onKey);
    return () => {
      offBlur();
      window.removeEventListener('keydown', onKey);
    };
  }, []);

  if (!settings)
    return (
      <main className="panel settings settings-loading">
        {loadError ? (
          <>
            <h1>Settings unavailable</h1>
            <p role="alert">{loadError}</p>
            <button type="button" onClick={() => setLoadAttempt((n) => n + 1)}>
              Try again
            </button>
            <button type="button" onClick={() => onClose(true)}>
              Close
            </button>
          </>
        ) : (
          <p role="status">Loading settings…</p>
        )}
      </main>
    );

  const save = async (patch: Partial<Settings>) => {
    setSaveStatus('saving');
    try {
      const next = await window.buddy.updateSettings(patch);
      setSettings(next);
      setSaveStatus('saved');
      if (patch.theme) onTheme(patch.theme);
      return true;
    } catch (e) {
      setSaveStatus('error');
      setNoteKind('error');
      setNote(message(e));
      void window.buddy
        .getSettings()
        .then(setSettings)
        .catch(() => {});
      return false;
    }
  };

  const tryRun = async (work: () => Promise<unknown>, ok: string) => {
    setNote('');
    setNoteKind('success');
    setBusy(true);
    try {
      await work();
      setNote(ok);
    } catch (e) {
      setNoteKind('error');
      setNote(message(e));
    } finally {
      setBusy(false);
    }
  };

  // The look changes on the desktop as it is picked; the panel shows it at once.
  const saveLook = (lyricsLook: LyricsLook) => {
    setSettings((cur) => (cur ? { ...cur, lyricsLook } : cur));
    void save({ lyricsLook });
  };

  const saveLyrics = (patch: Partial<LyricsSettings>) => {
    setLyricsProblem('');
    setSaveStatus('saving');
    setLyrics((cur) => (cur ? { ...cur, ...patch } : cur));
    return window.buddy.lyrics.updateSettings(patch).then(
      (next) => {
        setLyrics(next);
        setSaveStatus('saved');
        return true;
      },
      (e: unknown) => {
        setSaveStatus('error');
        setLyricsProblem(message(e));
        void window.buddy.lyrics
          .settings()
          .then(setLyrics)
          .catch(() => {});
        return false;
      },
    );
  };

  // The slider moves at once; Jarvis hears about it once it rests.
  const setLyricsOffset = (ms: number) => {
    setLyrics((cur) => (cur ? { ...cur, global_offset_ms: ms } : cur));
    pendingOffset.current = ms;
    setSaveStatus('saving');
    window.clearTimeout(offsetTimer.current);
    offsetTimer.current = window.setTimeout(() => {
      pendingOffset.current = null;
      trackWrite(saveLyrics({ global_offset_ms: ms }));
    }, 300);
  };

  const musicFailed = (error: unknown) => {
    setSaveStatus('error');
    setNoteKind('error');
    setNote(message(error));
    const previous = musicSnapshot.current;
    if (previous)
      setSettings((current) =>
        current
          ? {
              ...current,
              musicVolume: previous.volume,
              defaultMusicQuery: previous.defaultQuery,
            }
          : current,
      );
    void window.buddy.music
      .status()
      .then((music) => {
        musicSnapshot.current = music;
        setSettings((current) =>
          current
            ? {
                ...current,
                musicVolume: music.volume,
                defaultMusicQuery: music.defaultQuery,
              }
            : current,
        );
      })
      .catch(() => {});
  };

  const saveMusic = async (patch: Partial<MusicSettings>) => {
    setSaveStatus('saving');
    setNote('');
    try {
      const music = await window.buddy.music.settings(patch);
      musicSnapshot.current = music;
      return await save({ musicVolume: music.volume, defaultMusicQuery: music.defaultQuery });
    } catch (error) {
      musicFailed(error);
      return false;
    }
  };

  const hearVolume = () => {
    const volume = pendingVolume.current;
    if (sounding.current || volume === null) return;
    sounding.current = window.buddy.music.settings({ volume, moving: true }).then(
      () => {
        sounding.current = null;
        if (pendingVolume.current !== volume) hearVolume();
      },
      () => {
        sounding.current = null;
      },
    );
  };

  /** Saved after the last one that was heard, so that this one stands. */
  const saveVolume = (volume: number) => {
    pendingVolume.current = null;
    trackWrite(Promise.resolve(sounding.current).then(() => saveMusic({ volume })));
  };

  const setVolume = (volume: number) => {
    setSettings((current) => (current ? { ...current, musicVolume: volume } : current));
    pendingVolume.current = volume;
    setSaveStatus('saving');
    window.clearTimeout(volumeTimer.current);
    volumeTimer.current = window.setTimeout(() => saveVolume(volume), 400);
    hearVolume();
  };

  const trackWrite = (write: Promise<boolean>) => {
    deferredWrites.current.add(write);
    void write.finally(() => deferredWrites.current.delete(write));
  };

  // Closing the settings window must also save the last slider movement.
  closeWithFlush.current = async (refocus) => {
    if (closing.current) return;
    closing.current = true;
    window.clearTimeout(volumeTimer.current);
    window.clearTimeout(offsetTimer.current);
    if (pendingVolume.current !== null) saveVolume(pendingVolume.current);
    if (pendingOffset.current !== null) {
      const ms = pendingOffset.current;
      pendingOffset.current = null;
      trackWrite(saveLyrics({ global_offset_ms: ms }));
    }
    const results = await Promise.all(deferredWrites.current);
    closing.current = false;
    if (results.every(Boolean)) close.current(refocus);
  };

  const model = settings.models[provider];
  const keyName = provider === 'ollama' ? null : provider;

  const keyField = keyName && (
    <div className="row with-button">
      <label className="field-label">
        <span>
          API key
          {secrets[keyName] ? (
            <small className="up">Saved</small>
          ) : (
            keyName !== 'jarvis' && <small className="down">Needed before Koi can answer</small>
          )}
        </span>
        <input
          type="password"
          data-paste-target
          value={keyDraft}
          placeholder={
            secrets[keyName]
              ? 'Paste a new key to replace it'
              : keyName === 'jarvis'
                ? 'Only if Jarvis uses one'
                : 'Paste your key'
          }
          onChange={(e) => setKeyDraft(e.target.value)}
        />
      </label>
      <button
        type="button"
        disabled={busy || (!keyDraft.trim() && !secrets[keyName])}
        onClick={() =>
          void tryRun(
            async () => {
              setSecrets(await window.buddy.setSecret(keyName, keyDraft));
              setKeyDraft('');
            },
            keyDraft.trim() ? 'Key saved.' : 'Saved key cleared.',
          )
        }
      >
        {keyDraft.trim() || !secrets[keyName] ? 'Save key' : 'Clear key'}
      </button>
    </div>
  );

  const providerNote = PROVIDERS.find((p) => p.id === provider)?.note;

  return (
    <main className="panel settings">
      <header className="settings-head">
        <h1>Koi settings</h1>
        <span className={`settings-status ${saveStatus}`} role="status">
          {saveStatus === 'saving'
            ? 'Saving…'
            : saveStatus === 'saved'
              ? 'Saved'
              : saveStatus === 'error'
                ? 'Could not save'
                : ''}
        </span>
        <button
          type="button"
          className="close"
          onClick={() => closeWithFlush.current(true)}
          aria-label="Close settings"
        >
          ✕
        </button>
      </header>
      <nav className="settings-nav" aria-label="Settings sections">
        {SECTIONS.map((item) => (
          <button
            key={item.id}
            type="button"
            aria-current={section === item.id ? 'page' : undefined}
            onClick={() => {
              lastSection = item.id;
              setSection(item.id);
              setNote('');
            }}
          >
            <SectionIcon id={item.id} />
            {item.label}
          </button>
        ))}
      </nav>
      {jarvisUp === false && (
        <div className="settings-offline" role="status">
          <span>Jarvis is not running.</span>
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void tryRun(async () => {
                const r = await window.buddy.jarvis.start();
                if (r.error) throw new Error(r.text);
                setJarvisUp(true);
              }, 'Jarvis is running.')
            }
          >
            {busy ? 'Starting…' : 'Start Jarvis'}
          </button>
        </div>
      )}
      {section === 'lyrics' && (
        <LyricsBar
          server={lyrics}
          problem={lyricsProblem}
          onShow={(show) => trackWrite(saveLyrics({ show }))}
          onRetry={jarvisUp === false ? undefined : loadLyrics}
        />
      )}
      {note && (
        <p className={`note ${noteKind}`} role={noteKind === 'error' ? 'alert' : 'status'}>
          {note}
        </p>
      )}
      {section === 'lyrics' && lyrics && lyricsProblem && (
        <p className="note error" role="alert">
          {lyricsProblem}
        </p>
      )}
      <div
        className="settings-content"
        key={section}
        role="region"
        aria-label={`${SECTIONS.find((item) => item.id === section)?.label} settings`}
        tabIndex={section === 'music' ? undefined : 0}
      >
        <h2 className="visually-hidden">{SECTIONS.find((item) => item.id === section)?.label}</h2>

        {section === 'jarvis' && (
          <section className="ls">
            <fieldset className="provider-options">
              <legend>Replies come from</legend>
              <div className="provider-grid">
                {PROVIDERS.map((p) => (
                  <label key={p.id} className="provider-option">
                    <input
                      type="radio"
                      name="provider"
                      checked={provider === p.id}
                      onChange={() => {
                        setKeyDraft('');
                        void save({ provider: p.id });
                      }}
                    />
                    <span>{p.label}</span>
                  </label>
                ))}
              </div>
              {providerNote && <p className="hint">{providerNote}</p>}
            </fieldset>
            <ModelPicker
              key={provider}
              value={model}
              models={models}
              none={provider === 'jarvis' ? 'Same as Jarvis' : undefined}
              onPick={(value) => void save({ models: { ...settings.models, [provider]: value } })}
            />
            {provider === 'ollama' && (
              <label className="row">
                <span>Ollama address</span>
                <SettingsTextInput
                  address
                  value={settings.ollamaUrl}
                  onCommit={(value) => void save({ ollamaUrl: value })}
                />
              </label>
            )}
            {provider === 'jarvis' ? (
              <details
                className="ls-more"
                open={connection}
                onToggle={(e) => setConnection(e.currentTarget.open)}
              >
                <summary>Address and API key</summary>
                <label className="row">
                  <span>Jarvis address</span>
                  <SettingsTextInput
                    address
                    value={settings.jarvisUrl}
                    onCommit={(value) => void save({ jarvisUrl: value })}
                  />
                </label>
                {keyField}
              </details>
            ) : (
              keyField
            )}
          </section>
        )}

        {section === 'koi' && (
          <section className="ls">
            <Choice
              legend="Theme"
              options={[
                { value: 'light', label: 'Light' },
                { value: 'dark', label: 'Dark' },
              ]}
              value={settings.theme}
              onChange={(theme) => void save({ theme })}
            />
            <Slider
              label="Koi size"
              value={settings.spriteScale}
              text={`${Math.round(32 * crispScale(settings.spriteScale, window.devicePixelRatio))} px`}
              range={[MIN_SPRITE_SCALE, MAX_SPRITE_SCALE]}
              step={SPRITE_SCALE_STEP}
              onChange={(spriteScale) => void save({ spriteScale })}
              onReset={
                Math.abs(settings.spriteScale - DEFAULT_SPRITE_SCALE) < 0.01
                  ? undefined
                  : () => void save({ spriteScale: DEFAULT_SPRITE_SCALE })
              }
            />
            <p className="hint">
              You can also hold <kbd>Ctrl</kbd> and scroll on her face.
              {shortcut && (
                <>
                  {' '}
                  <kbd>{shortcut}</kbd> brings her to the front, ready to type.
                </>
              )}
            </p>
            <label className="row">
              <span>Translate into</span>
              <select
                value={settings.translateLanguage}
                onChange={(e) => void save({ translateLanguage: e.target.value })}
              >
                {TRANSLATE_LANGUAGES.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.name}
                  </option>
                ))}
              </select>
            </label>
            <p className="hint">
              Double-click a word in Koi’s bubble, or press Translate under a reply. The words are
              sent to Google Translate.
            </p>
          </section>
        )}

        {section === 'music' && (
          <fieldset className="settings-group" disabled={jarvisUp === false}>
            <MusicSection
              up={jarvisUp}
              onSave={(patch) => {
                const write = saveMusic(patch);
                trackWrite(write);
                return write;
              }}
              volume={settings.musicVolume}
              onVolume={setVolume}
            />
          </fieldset>
        )}

        {section === 'lyrics' && (
          <LyricsSection
            look={settings.lyricsLook}
            onLook={saveLook}
            server={lyrics}
            onServer={(patch) => trackWrite(saveLyrics(patch))}
            onOffset={setLyricsOffset}
            onClear={() => void tryRun(() => window.buddy.lyrics.clear(), 'Saved lyrics cleared.')}
          />
        )}

        {section === 'jarvis' && (
          <section className="ls">
            <h3>Start page</h3>
            {!startpage && (
              <p className="hint" role="status">
                {jarvisUp === false
                  ? 'Signing in needs Jarvis.'
                  : startpageProblem
                    ? 'Could not check the start page.'
                    : 'Checking the start page…'}
              </p>
            )}
            {startpage && !startpage.configured && (
              <p className="hint">
                Not set up yet. Run <code>jarvis buddy login-startpage</code> in a terminal.
              </p>
            )}
            {startpage?.configured && startpage.signedIn && (
              <div className="row">
                <span>Signed in as {startpage.email}</span>
                <button
                  type="button"
                  onClick={() =>
                    void tryRun(async () => {
                      await window.buddy.startpage.signOut();
                      setStartpage(await window.buddy.startpage.status());
                    }, 'Signed out.')
                  }
                >
                  Sign out
                </button>
              </div>
            )}
            {startpage?.configured && !startpage.signedIn && (
              <>
                <div className="row">
                  <label className="field-label">
                    <span>Email</span>
                    <input
                      type="email"
                      value={emailDraft}
                      onChange={(e) => setEmailDraft(e.target.value)}
                      onBlur={() => {
                        if (emailDraft.trim() !== settings.startpageEmail)
                          void save({ startpageEmail: emailDraft.trim() });
                      }}
                      placeholder="you@example.com"
                    />
                  </label>
                  <button
                    type="button"
                    disabled={busy || !emailDraft.trim()}
                    onClick={() =>
                      void tryRun(async () => {
                        await window.buddy.startpage.sendCode(emailDraft.trim());
                        setAwaitingSignIn(true);
                      }, 'Email sent. Open the link on this PC, or paste the code or link below.')
                    }
                  >
                    Send sign-in email
                  </button>
                </div>
                <div className="row">
                  <label className="field-label">
                    <span>Code or link</span>
                    <input
                      data-paste-target
                      value={code}
                      onChange={(e) => setCode(e.target.value)}
                      placeholder="123456 or https://..."
                    />
                  </label>
                  <button
                    type="button"
                    disabled={busy || !code.trim() || !emailDraft.trim()}
                    onClick={() =>
                      void tryRun(async () => {
                        setStartpage(await window.buddy.startpage.verify(emailDraft.trim(), code));
                        setCode('');
                      }, 'Signed in.')
                    }
                  >
                    Verify
                  </button>
                </div>
              </>
            )}
          </section>
        )}
      </div>
    </main>
  );
}

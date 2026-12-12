import { useEffect, useRef, useState } from 'react';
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
import { LyricsSettings as LyricsSection } from './LyricsSettings';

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
  const [startpage, setStartpage] = useState<StartpageStatus | null>(null);
  const [code, setCode] = useState('');
  const [awaitingSignIn, setAwaitingSignIn] = useState(false);
  const [note, setNote] = useState('');
  const volumeTimer = useRef<number | undefined>(undefined);
  const [shortcut, setShortcut] = useState('');
  const [lyrics, setLyrics] = useState<LyricsSettings | null>(null);
  const [lyricsProblem, setLyricsProblem] = useState('');
  const offsetTimer = useRef<number | undefined>(undefined);

  // Lyrics settings live in Jarvis. "Show" also changes from her menu, the tray and chat.
  useEffect(() => {
    window.buddy.lyrics.settings().then(setLyrics, (e: unknown) => setLyricsProblem(message(e)));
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
    void window.buddy.getSettings().then(setSettings);
    void window.buddy.secretStatus().then(setSecrets);
    void window.buddy.jarvis.isRunning().then(setJarvisUp);
    // Music settings live in Jarvis; show what it has when it is running.
    window.buddy.music
      .status()
      .then((m) =>
        setSettings((s) =>
          s ? { ...s, musicVolume: m.volume, defaultMusicQuery: m.defaultQuery } : s,
        ),
      )
      .catch(() => {});
  }, []);

  // The sign-in can finish in the browser, so keep asking until it shows up.
  useEffect(() => {
    let stop = false;
    const refresh = () =>
      window.buddy.startpage
        .status()
        .then((s) => {
          if (!stop) setStartpage(s);
        })
        .catch(() => {
          if (!stop) setStartpage(null);
        });
    void refresh();
    const timer = window.setInterval(() => {
      if (!startpage?.signedIn) void refresh();
    }, 3000);
    return () => {
      stop = true;
      window.clearInterval(timer);
    };
  }, [startpage?.signedIn]);

  const provider = settings?.provider ?? 'jarvis';

  useEffect(() => {
    setModels([]);
    if (!settings) return;
    if ((provider === 'gemini' || provider === 'claude') && !secrets[provider]) return;
    window.buddy
      .listModels(provider)
      .then(setModels)
      .catch((e: unknown) => setNote(message(e)));
    // Only re-list when the provider or its key changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [provider, secrets, settings !== null]);

  const loaded = settings !== null;
  const ready = useRef(onReady);
  ready.current = onReady;
  useEffect(() => {
    if (loaded) ready.current();
  }, [loaded]);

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
      if (!keepOpen.current && !pasting) close.current(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') close.current(true);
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

  if (!settings) return <main className="panel settings">Loading...</main>;

  const save = async (patch: Partial<Settings>) => {
    const next = await window.buddy.updateSettings(patch);
    setSettings(next);
    if (patch.theme) onTheme(patch.theme);
  };

  const tryRun = async (work: () => Promise<unknown>, ok: string) => {
    setNote('');
    try {
      await work();
      setNote(ok);
    } catch (e) {
      setNote(message(e));
    }
  };

  // The look changes on the desktop as it is picked; the panel shows it at once.
  const saveLook = (lyricsLook: LyricsLook) => {
    setSettings((cur) => (cur ? { ...cur, lyricsLook } : cur));
    void save({ lyricsLook });
  };

  const saveLyrics = (patch: Partial<LyricsSettings>) => {
    setLyrics((cur) => (cur ? { ...cur, ...patch } : cur));
    window.buddy.lyrics.updateSettings(patch).then(setLyrics, (e: unknown) => setNote(message(e)));
  };

  // The slider moves at once; Jarvis hears about it once it rests.
  const setLyricsOffset = (ms: number) => {
    setLyrics((cur) => (cur ? { ...cur, global_offset_ms: ms } : cur));
    window.clearTimeout(offsetTimer.current);
    offsetTimer.current = window.setTimeout(() => saveLyrics({ global_offset_ms: ms }), 300);
  };

  const setVolume = (volume: number) => {
    void save({ musicVolume: volume });
    window.clearTimeout(volumeTimer.current);
    volumeTimer.current = window.setTimeout(() => {
      window.buddy.music.settings({ volume }).catch((e: unknown) => setNote(message(e)));
    }, 400);
  };

  const model = settings.models[provider];
  const keyName = provider === 'ollama' ? null : provider;

  return (
    <main className="panel settings">
      <header className="settings-head">
        <h1>Settings</h1>
        <button
          type="button"
          className="close"
          onClick={() => onClose(true)}
          aria-label="Close settings"
        >
          ✕
        </button>
      </header>

      <section>
        <h2>Brain</h2>
        {PROVIDERS.map((p) => (
          <label key={p.id} className="row">
            <input
              type="radio"
              name="provider"
              checked={provider === p.id}
              onChange={() => void save({ provider: p.id })}
            />
            <span>
              {p.label} {p.note && <small>{p.note}</small>}
            </span>
          </label>
        ))}
        <label className="row">
          <span>
            Model {provider === 'jarvis' && <small>(blank uses the one Jarvis serves)</small>}
          </span>
          <input
            list="model-ids"
            value={model}
            onChange={(e) =>
              void save({ models: { ...settings.models, [provider]: e.target.value } })
            }
          />
          <datalist id="model-ids">
            {models.map((m) => (
              <option key={m} value={m} />
            ))}
          </datalist>
        </label>
        {provider === 'jarvis' && (
          <>
            <label className="row">
              <span>
                Jarvis address{' '}
                <small>{jarvisUp === null ? '' : jarvisUp ? '(running)' : '(not running)'}</small>
              </span>
              <input
                value={settings.jarvisUrl}
                onChange={(e) => void save({ jarvisUrl: e.target.value })}
              />
              {jarvisUp === false && (
                <button
                  type="button"
                  onClick={() =>
                    void tryRun(async () => {
                      const r = await window.buddy.jarvis.start();
                      if (r.error) throw new Error(r.text);
                      setJarvisUp(true);
                    }, 'Jarvis is running.')
                  }
                >
                  Start Jarvis
                </button>
              )}
            </label>
          </>
        )}
        {provider === 'ollama' && (
          <label className="row">
            <span>Ollama address</span>
            <input
              value={settings.ollamaUrl}
              onChange={(e) => void save({ ollamaUrl: e.target.value })}
            />
          </label>
        )}
        {keyName && (
          <label className="row">
            <span>
              {keyName === 'jarvis' ? 'Jarvis API key, if it uses one' : 'API key'}{' '}
              {secrets[keyName] ? <small>(saved)</small> : <small>(none)</small>}
            </span>
            <input
              type="password"
              data-paste-target
              value={keyDraft}
              onChange={(e) => setKeyDraft(e.target.value)}
            />
            <button
              type="button"
              onClick={() =>
                void tryRun(async () => {
                  setSecrets(await window.buddy.setSecret(keyName, keyDraft));
                  setKeyDraft('');
                }, 'Key saved.')
              }
            >
              Save key
            </button>
          </label>
        )}
      </section>

      <section>
        <h2>Start page</h2>
        {!startpage && <p>Start Jarvis to sign in to the start page.</p>}
        {startpage && !startpage.configured && (
          <p>
            Not set up yet. Run <code>jarvis buddy login-startpage</code> in a terminal.
          </p>
        )}
        {startpage?.configured && startpage.signedIn && (
          <p className="row">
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
          </p>
        )}
        {startpage?.configured && !startpage.signedIn && (
          <>
            <label className="row">
              <span>Email</span>
              <input
                value={settings.startpageEmail}
                onChange={(e) => void save({ startpageEmail: e.target.value })}
                placeholder="you@example.com"
              />
              <button
                type="button"
                onClick={() =>
                  void tryRun(async () => {
                    await window.buddy.startpage.sendCode(settings.startpageEmail);
                    setAwaitingSignIn(true);
                  }, 'Email sent. Open the link on this PC, or paste the code or link below.')
                }
              >
                Send sign-in email
              </button>
            </label>
            <label className="row">
              <span>Code or link</span>
              <input
                data-paste-target
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="123456 or https://..."
              />
              <button
                type="button"
                onClick={() =>
                  void tryRun(async () => {
                    setStartpage(
                      await window.buddy.startpage.verify(settings.startpageEmail, code),
                    );
                    setCode('');
                  }, 'Signed in.')
                }
              >
                Verify
              </button>
            </label>
          </>
        )}
      </section>

      <section>
        <h2>Music</h2>
        <label className="row">
          <span>Usual background music</span>
          <input
            value={settings.defaultMusicQuery}
            onChange={(e) => void save({ defaultMusicQuery: e.target.value })}
            onBlur={(e) =>
              window.buddy.music
                .settings({ defaultQuery: e.target.value })
                .catch((err: unknown) => setNote(message(err)))
            }
          />
        </label>
        <label className="row">
          <span>Volume {settings.musicVolume}</span>
          <input
            type="range"
            min={0}
            max={100}
            value={settings.musicVolume}
            onChange={(e) => setVolume(Number(e.target.value))}
          />
        </label>
      </section>

      <section>
        <h2>Lyrics</h2>
        <LyricsSection
          look={settings.lyricsLook}
          onLook={saveLook}
          server={lyrics}
          serverProblem={lyricsProblem}
          onServer={saveLyrics}
          onOffset={setLyricsOffset}
          onClear={() => void tryRun(() => window.buddy.lyrics.clear(), 'Saved lyrics cleared.')}
        />
      </section>

      <section>
        <h2>Look</h2>
        <label className="row">
          <span>
            Koi size{' '}
            <small>
              {Math.round(32 * crispScale(settings.spriteScale, window.devicePixelRatio))} px
            </small>
          </span>
          <input
            type="range"
            min={MIN_SPRITE_SCALE}
            max={MAX_SPRITE_SCALE}
            step={SPRITE_SCALE_STEP}
            value={settings.spriteScale}
            onChange={(e) => void save({ spriteScale: Number(e.target.value) })}
          />
        </label>
        <div className="row">
          <small className="hint">Or Ctrl + scroll on her face.</small>
          <button
            type="button"
            onClick={() => void save({ spriteScale: DEFAULT_SPRITE_SCALE })}
            disabled={Math.abs(settings.spriteScale - DEFAULT_SPRITE_SCALE) < 0.01}
          >
            Reset size
          </button>
        </div>
        {shortcut && (
          <p className="hint">
            <kbd>{shortcut}</kbd> brings her back if she goes missing.
          </p>
        )}
        <label className="row">
          <span>Theme</span>
          <select
            value={settings.theme}
            onChange={(e) => void save({ theme: e.target.value as Settings['theme'] })}
          >
            <option value="light">Light</option>
            <option value="dark">Dark</option>
          </select>
        </label>
      </section>

      <section>
        <h2>Translation</h2>
        <label className="row">
          <span>Language</span>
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
          Double-click a word in her bubble to translate it. Words you translate are sent to Google
          Translate.
        </p>
      </section>

      {note && <p className="note">{note}</p>}

      <footer className="settings-foot">
        <button type="button" onClick={() => onClose(true)}>
          Done
        </button>
      </footer>
    </main>
  );
}

import { useEffect, useState } from 'react';
import { crispScale, DEFAULT_SPRITE_SCALE, type Settings } from '@shared/types';
import { Buddy } from './Buddy';
import { useLyrics, useLyricsLook } from './Lyrics';
import { LYRICS_INTERACTIVE, LyricsDisplay } from './LyricsDisplay';
import { SettingsPanel } from './SettingsPanel';

/** Parts of the window that take the mouse; clicks anywhere else go to the window behind her. */
const INTERACTIVE = `.sprite-row, .bubble.show, .lookup-card, .input-panel, ${LYRICS_INTERACTIVE}`;

/** The settings window loads this page too, with #settings, and the lyrics window with #lyrics. */
const PAGE = window.location.hash;

export function App() {
  if (PAGE === '#settings') return <SettingsWindow />;
  if (PAGE === '#lyrics') return <LyricsWindow />;
  return <BuddyWindow />;
}

/** Follows the theme and size chosen in settings, wherever they were changed. */
function useSettings(): {
  theme: Settings['theme'];
  setTheme: (theme: Settings['theme']) => void;
  scale: number;
} {
  const [theme, setTheme] = useState<Settings['theme']>('light');
  const [scale, setScale] = useState(DEFAULT_SPRITE_SCALE);

  useEffect(() => {
    const apply = (s: Settings) => {
      setTheme(s.theme);
      setScale(s.spriteScale);
    };
    void window.buddy.getSettings().then(apply);
    return window.buddy.onSettings(apply);
  }, []);

  useEffect(() => {
    document.documentElement.dataset['theme'] = theme;
  }, [theme]);

  return { theme, setTheme, scale };
}

function BuddyWindow() {
  const { scale } = useSettings();
  const [dpr, setDpr] = useState(() => window.devicePixelRatio || 1);
  const [settings, setSettings] = useState({ open: false, refocus: false });

  // Moving to a monitor with other Windows scaling changes the pixel ratio; redraw crisp.
  useEffect(() => {
    const query = window.matchMedia(`(resolution: ${dpr}dppx)`);
    const changed = () => setDpr(window.devicePixelRatio || 1);
    query.addEventListener('change', changed);
    return () => query.removeEventListener('change', changed);
  }, [dpr]);

  const px = crispScale(scale, dpr);
  useEffect(() => {
    document.documentElement.style.setProperty('--px', String(px));
  }, [px]);

  usePassthrough(INTERACTIVE);

  useEffect(() => window.buddy.settingsWindow.onChanged(setSettings), []);

  return (
    <div className="app">
      <Buddy
        face={32 * px}
        dpr={dpr}
        onOpenSettings={() => window.buddy.settingsWindow.toggle()}
        settingsOpen={settings.open}
        settingsRefocus={settings.refocus}
      />
    </div>
  );
}

/** The panel is drawn afresh each time settings open, and dropped while the window is hidden. */
function SettingsWindow() {
  const { setTheme } = useSettings();
  const [open, setOpen] = useState(false);

  useEffect(() => {
    void window.buddy.settingsWindow.isOpen().then(setOpen);
    return window.buddy.settingsWindow.onOpen(setOpen);
  }, []);

  return (
    <div className="app app-settings">
      {open && (
        <SettingsPanel
          onClose={(refocus) => window.buddy.settingsWindow.close(refocus)}
          onReady={() => window.buddy.settingsWindow.ready()}
          onTheme={setTheme}
        />
      )}
    </div>
  );
}

/**
 * Clicks go through the window except over the parts in `interactive`. The window
 * still hears the mouse move while clicks go through, so it knows when to take them.
 */
function usePassthrough(interactive: string) {
  useEffect(() => {
    let ignoring: boolean | null = null;
    const onMove = (e: MouseEvent) => {
      const target = e.target instanceof Element ? e.target : null;
      const ignore = !target?.closest(interactive);
      if (ignore !== ignoring) {
        ignoring = ignore;
        window.buddy.setPassthrough(ignore);
      }
    };
    document.addEventListener('mousemove', onMove);
    return () => document.removeEventListener('mousemove', onMove);
  }, [interactive]);
}

/** Lyrics placed on the screen, in a clear window of their own over everything else. */
function LyricsWindow() {
  const lyrics = useLyrics();
  const look = useLyricsLook();
  usePassthrough(LYRICS_INTERACTIVE);
  return (
    <main>
      <h1 className="visually-hidden">Lyrics</h1>
      <LyricsDisplay lyrics={lyrics} look={look} />
    </main>
  );
}

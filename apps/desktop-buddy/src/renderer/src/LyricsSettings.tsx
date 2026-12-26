import { useEffect, useId, useState, type ReactNode } from 'react';
import { secondsText } from '@shared/lyrics';
import {
  BACKGROUND_RANGE,
  LINE_RANGE,
  placedOnScreen,
  SIZE_RANGE,
  TEXT_RANGE,
  type LyricsCardFields,
  type LyricsDesign,
  type LyricsLook,
  type LyricsTheme,
  type MultiLineDesign,
} from '@shared/lyricsLook';
import { chosenScreen, type ScreenInfo } from '@shared/screens';
import type { LyricsPreviewState, LyricsSettings as ServerSettings } from '@shared/types';
import koiFace from '../../../assets/koi/koi_smile.png';
import { Check, Choice, Slider, type Option } from './SettingsControls';
import './lyrics-settings.css';

// ---------- design pictures ----------

const FACE = <image className="ls-face" href={koiFace} x="37" y="37" width="22" height="22" />;
const SCREEN = <rect className="ls-screen" x="2" y="2" width="92" height="56" rx="5" />;

const PICTURES: Record<LyricsDesign, ReactNode> = {
  island: (
    <>
      {SCREEN}
      <rect className="ls-fill" x="24" y="8" width="48" height="11" rx="5.5" />
    </>
  ),
  captions: (
    <>
      {SCREEN}
      <rect className="ls-fill" x="13" y="34" width="58" height="8" rx="4" />
      <rect className="ls-soft" x="27" y="46" width="56" height="6" rx="3" />
    </>
  ),
  stack: (
    <>
      <rect className="ls-tint" x="16" y="2" width="64" height="33" rx="5" />
      <rect className="ls-soft" x="28" y="7" width="40" height="4" rx="2" />
      <rect className="ls-fill" x="22" y="15" width="52" height="7" rx="3.5" />
      <rect className="ls-soft" x="26" y="26" width="44" height="4" rx="2" />
      {FACE}
    </>
  ),
  bubble: (
    <>
      <rect className="ls-tint" x="18" y="2" width="60" height="28" rx="11" />
      <path className="ls-tint" d="M43 30h10l-5 6z" />
      <rect className="ls-fill" x="27" y="8" width="42" height="7" rx="3.5" />
      <rect className="ls-soft" x="34" y="20" width="28" height="4" rx="2" />
      {FACE}
    </>
  ),
  columns: (
    <>
      <rect className="ls-tint" x="28" y="1" width="40" height="35" rx="5" />
      <rect className="ls-fill" x="55" y="5" width="7" height="27" rx="3.5" />
      <rect className="ls-soft" x="45" y="5" width="5" height="20" rx="2.5" />
      <rect className="ls-soft" x="35" y="5" width="5" height="24" rx="2.5" />
      {FACE}
    </>
  ),
};

const DESIGNS: { value: LyricsDesign; label: string; about: string }[] = [
  { value: 'island', label: 'Island', about: 'One line in a small pill' },
  { value: 'captions', label: 'Captions', about: 'Large lines across the screen' },
  { value: 'stack', label: 'Stack', about: 'Several lines next to Koi' },
  { value: 'bubble', label: 'Bubble', about: 'Koi sings along in a bubble' },
  { value: 'columns', label: 'Vertical', about: 'Vertical for Chinese and Japanese' },
];

const THEMES: { value: LyricsTheme; label: string }[] = [
  { value: 'dark', label: 'Dark' },
  { value: 'light', label: 'Light' },
  { value: 'glass', label: 'Glass' },
  { value: 'candy', label: 'Candy' },
  { value: 'pixel', label: 'Pixel' },
];

/** Choices shown as pictures, five to a row. */
function Tiles<T extends string>({
  legend,
  note,
  options,
  value,
  onChange,
  picture,
  className,
}: {
  legend: string;
  note?: string | undefined;
  options: readonly { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
  picture: (value: T) => ReactNode;
  className: string;
}) {
  const name = useId();
  return (
    <fieldset className="ls-field">
      <legend>
        {legend}
        {note && <small>{note}</small>}
      </legend>
      <div className="ls-tiles">
        {options.map((o) => (
          <label key={o.value} className={className}>
            <input
              type="radio"
              name={name}
              checked={value === o.value}
              onChange={() => onChange(o.value)}
            />
            {picture(o.value)}
            <span>{o.label}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

// ---------- the section ----------

const ISLAND_PLACES: Option<LyricsLook['islandPlace']>[] = [
  { value: 'top', label: 'Top' },
  { value: 'top-right', label: 'Top right' },
  { value: 'clock', label: 'By the clock' },
  { value: 'her', label: 'Beside Koi' },
];

const CAPTION_PLACES: Option<LyricsLook['captionsPlace']>[] = [
  { value: 'bottom', label: 'Bottom' },
  { value: 'top', label: 'Top' },
];

const BACKDROPS: Option<LyricsLook['backdrop']>[] = [
  { value: 'solid', label: 'Solid' },
  { value: 'translucent', label: 'See-through' },
  { value: 'none', label: 'Text only' },
  { value: 'custom', label: 'Custom' },
];

/** The highlight colours as each theme draws them (lyrics.css). */
function highlights(theme: LyricsTheme): Option<LyricsLook['highlight']>[] {
  const [cyan, pink, gold] =
    theme === 'light'
      ? ['#00739c', '#c0266c', '#8a5d00']
      : theme === 'candy'
        ? ['#00739c', '#b8226a', '#8a5d00']
        : ['#5fe0ff', '#ff8ac8', '#ffd45c'];
  return [
    { value: 'auto', label: 'Auto' },
    { value: 'cyan', label: 'Cyan', dot: cyan! },
    { value: 'pink', label: 'Pink', dot: pink! },
    { value: 'gold', label: 'Gold', dot: gold! },
  ];
}

const CARD_FIELDS: { key: keyof LyricsCardFields; label: string }[] = [
  { key: 'cover', label: 'Cover art' },
  { key: 'artist', label: 'Artist' },
  { key: 'album', label: 'Album' },
  { key: 'year', label: 'Year' },
  { key: 'player', label: 'Player' },
  { key: 'source', label: 'Lyrics source' },
];

const LINK_SERVICES: Option<LyricsLook['linkService']>[] = [
  { value: 'auto', label: 'The app playing it' },
  { value: 'ytmusic', label: 'YouTube Music' },
  { value: 'spotify', label: 'Spotify' },
  { value: 'apple', label: 'Apple Music' },
  { value: 'youtube', label: 'YouTube' },
];

function range(from: number, to: number): Option<number>[] {
  return Array.from({ length: to - from + 1 }, (_, i) => ({
    value: from + i,
    label: String(from + i),
  }));
}

/** Whether the sample song is showing, kept in step with the desktop. */
function usePreview(): LyricsPreviewState {
  const [state, setState] = useState<LyricsPreviewState>({ on: false, song: '' });
  useEffect(() => {
    let heard = false;
    const off = window.buddy.lyrics.onPreview((s) => {
      heard = true;
      setState(s);
    });
    void window.buddy.lyrics.previewState().then((s) => {
      if (!heard) setState(s);
    });
    return off;
  }, []);
  return state;
}

function previewText({ on, song }: LyricsPreviewState): string {
  if (on)
    return song
      ? `A sample song is showing in place of ${song}.`
      : 'A sample song is showing on your desktop.';
  return song
    ? `Shows a short sample song in place of ${song} for half a minute.`
    : 'Shows a short sample song on your desktop.';
}

function timingText(ms: number): string {
  return ms === 0 ? 'No change' : `${secondsText(ms)} ${ms > 0 ? 'earlier' : 'later'}`;
}

/** The lyrics switch and the preview button, in reach while the settings under them scroll. */
export function LyricsBar({
  server,
  problem,
  onShow,
  onRetry,
}: {
  server: ServerSettings | null;
  problem: string;
  onShow: (show: boolean) => void;
  /** Left out while Jarvis is not running: the panel then offers to start it. */
  onRetry: (() => void) | undefined;
}) {
  const previewing = usePreview();
  const hintId = useId();
  return (
    <div className="ls ls-bar">
      {server ? (
        <label className="ls-switch">
          <input
            type="checkbox"
            role="switch"
            checked={server.show}
            onChange={(e) => onShow(e.target.checked)}
          />
          <span>Show lyrics</span>
        </label>
      ) : (
        <p className="ls-bar-state" role="status">
          {problem || 'Checking Jarvis…'}
          {problem && onRetry && (
            <button type="button" className="ls-link" onClick={onRetry}>
              Try again
            </button>
          )}
        </p>
      )}
      <button
        type="button"
        className="ls-preview"
        aria-describedby={hintId}
        title={previewText(previewing)}
        onClick={() => window.buddy.lyrics.preview(!previewing.on)}
      >
        <svg viewBox="0 0 16 16" aria-hidden="true">
          {previewing.on ? (
            <rect x="3.5" y="3.5" width="9" height="9" rx="1.5" />
          ) : (
            <path d="M5 2.8v10.4a.6.6 0 0 0 .9.5l8-5.2a.6.6 0 0 0 0-1l-8-5.2a.6.6 0 0 0-.9.5z" />
          )}
        </svg>
        {previewing.on ? 'Stop preview' : 'Preview'}
      </button>
      <span id={hintId} className="visually-hidden" role="status">
        {previewText(previewing)}
      </span>
    </div>
  );
}

/** Clearing cannot be undone, so it asks once more in place. */
function ClearLyrics({ onClear }: { onClear: () => void }) {
  const [asking, setAsking] = useState(false);
  return (
    <div className="ls-clear">
      {asking ? (
        <>
          <p>Clear every saved lyric, song timing and hidden song?</p>
          <button
            type="button"
            className="danger"
            onClick={() => {
              setAsking(false);
              onClear();
            }}
          >
            Clear
          </button>
          <button type="button" autoFocus onClick={() => setAsking(false)}>
            Keep
          </button>
        </>
      ) : (
        <button type="button" onClick={() => setAsking(true)}>
          Clear saved lyrics…
        </button>
      )}
    </div>
  );
}

const HER_SCREEN = 'her';

/** Which monitor the lyrics are on; there is nothing to choose while only one is connected. */
function ScreenChoice({
  look,
  onChange,
}: {
  look: LyricsLook;
  onChange: (patch: Pick<LyricsLook, 'screen' | 'monitor'>) => void;
}) {
  const [screens, setScreens] = useState<ScreenInfo[]>([]);
  useEffect(() => {
    void window.buddy.screens.get().then(setScreens);
    return window.buddy.screens.onChange(setScreens);
  }, []);
  if (screens.length < 2) return null;

  const chosen = chosenScreen(look, screens);
  const away = look.screen === 'monitor' && !chosen ? look.monitor : null;
  return (
    <div>
      <Choice
        legend="Screen"
        options={[
          { value: HER_SCREEN, label: 'Same as Koi' },
          ...screens.map((s) => ({
            value: String(s.id),
            label: s.main && !/main/i.test(s.name) ? `${s.name} (main)` : s.name,
          })),
          ...(away ? [{ value: String(away.id), label: `${away.name} (unplugged)` }] : []),
        ]}
        value={chosen ? String(chosen.id) : away ? String(away.id) : HER_SCREEN}
        onChange={(value) => {
          const picked = screens.find((s) => String(s.id) === value);
          if (picked)
            onChange({ screen: 'monitor', monitor: { id: picked.id, name: picked.name } });
          else if (value === HER_SCREEN) onChange({ screen: 'her', monitor: null });
        }}
      />
      {away && <p className="ls-hint">Lyrics show on Koi’s screen until {away.name} is back.</p>}
    </div>
  );
}

/**
 * The lyrics part of settings: how they look (saved with the buddy, applied on the
 * desktop as it changes) and how Jarvis finds them (saved in Jarvis).
 */
export function LyricsSettings({
  look,
  onLook,
  server,
  onServer,
  onOffset,
  onClear,
}: {
  look: LyricsLook;
  onLook: (next: LyricsLook) => void;
  server: ServerSettings | null;
  onServer: (patch: Partial<ServerSettings>) => void;
  onOffset: (ms: number) => void;
  onClear: () => void;
}) {
  const set = (patch: Partial<LyricsLook>) => onLook({ ...look, ...patch });
  const multi: MultiLineDesign | null = look.design === 'island' ? null : look.design;
  const card = (key: keyof LyricsCardFields, on: boolean) =>
    set({ card: { ...look.card, [key]: on } });
  const needsOnline = look.card.year && server !== null && !server.online;

  return (
    <>
      <section className="ls">
        <Tiles
          legend="Design"
          note={DESIGNS.find((d) => d.value === look.design)?.about}
          options={DESIGNS}
          value={look.design}
          onChange={(design) => set({ design })}
          className="ls-tile"
          picture={(d) => (
            <svg viewBox="0 0 96 60" aria-hidden="true">
              {PICTURES[d]}
            </svg>
          )}
        />
        {look.design === 'island' && (
          <Choice
            legend="Position"
            options={ISLAND_PLACES}
            value={look.islandPlace}
            onChange={(islandPlace) => set({ islandPlace })}
          />
        )}
        {(look.design === 'captions' || multi) && (
          <div className="ls-pair">
            {look.design === 'captions' && (
              <Choice
                legend="Position"
                options={CAPTION_PLACES}
                value={look.captionsPlace}
                onChange={(captionsPlace) => set({ captionsPlace })}
              />
            )}
            {multi && (
              <Choice
                legend="Lines"
                options={range(...LINE_RANGE[multi])}
                value={look.lines[multi]}
                onChange={(n) => set({ lines: { ...look.lines, [multi]: n } })}
              />
            )}
          </div>
        )}
        {look.design === 'captions' && (
          <Choice
            legend="Words light up"
            options={[
              { value: 'words', label: 'One by one' },
              { value: 'smooth', label: 'In a smooth sweep' },
            ]}
            value={look.fill}
            onChange={(fill) => set({ fill })}
          />
        )}
        {placedOnScreen(look) && <ScreenChoice look={look} onChange={set} />}
      </section>

      <section className="ls">
        <Tiles
          legend="Colours"
          options={THEMES}
          value={look.theme}
          onChange={(theme) => set({ theme })}
          className="ls-tile ls-theme"
          picture={(t) => (
            <b className={`ls-swatch ${t}`} aria-hidden="true">
              Aa
            </b>
          )}
        />
        <Choice
          legend="Highlight"
          options={highlights(look.theme)}
          value={look.highlight}
          onChange={(highlight) => set({ highlight })}
        />
        <Choice
          legend="Background"
          options={BACKDROPS}
          value={look.backdrop}
          onChange={(backdrop) => set({ backdrop })}
        />
        {look.backdrop === 'custom' && (
          <div className="ls-sliders">
            <Slider
              label="Background opacity"
              value={look.background}
              range={BACKGROUND_RANGE}
              step={5}
              onChange={(background) => set({ background })}
            />
            <Slider
              label="Text opacity"
              value={look.text}
              range={TEXT_RANGE}
              step={5}
              onChange={(text) => set({ text })}
            />
          </div>
        )}
        <Slider
          label="Text size"
          value={look.size}
          range={SIZE_RANGE}
          step={10}
          onChange={(size) => set({ size })}
          onReset={look.size === 100 ? undefined : () => set({ size: 100 })}
        />
      </section>

      {server && (
        <section className="ls">
          {/* Left shows lines earlier, so the slider holds the offset's opposite. */}
          <Slider
            id="ls-timing"
            label="Timing for all songs"
            value={-server.global_offset_ms}
            text={timingText(server.global_offset_ms)}
            range={[-1000, 1000]}
            step={100}
            onChange={(v) => onOffset(v === 0 ? 0 : -v)}
            onReset={server.global_offset_ms === 0 ? undefined : () => onOffset(0)}
            ends={['Earlier', 'Later']}
          />
          <p className="ls-hint">
            Lyrics running behind, for example on Bluetooth headphones? Move towards Earlier.
          </p>
        </section>
      )}

      <section className="ls">
        <h3>Song details</h3>
        <Check checked={look.title} onChange={(title) => set({ title })}>
          Show the song title with the lyrics
        </Check>
        <fieldset className="ls-field">
          <legend>Song card</legend>
          <div className="ls-grid">
            {CARD_FIELDS.map((f) => (
              <label key={f.key}>
                <input
                  type="checkbox"
                  checked={look.card[f.key]}
                  onChange={(e) => card(f.key, e.target.checked)}
                />
                <span>{f.label}</span>
              </label>
            ))}
          </div>
          <p className="ls-hint">
            {look.card.cover
              ? `${look.cardOnHover ? 'Point at' : 'Click'} the picture next to the lyrics to open the card.`
              : 'Right-click Koi, then Lyrics and Song details, to open the card.'}
          </p>
          {needsOnline && (
            <p className="ls-hint ls-warn">The year needs online lookup, under Finding lyrics.</p>
          )}
        </fieldset>
        <div className="ls-select">
          <label htmlFor="ls-links">Song card links open</label>
          <select
            id="ls-links"
            value={look.links ? look.linkService : 'off'}
            onChange={(e) =>
              set(
                e.target.value === 'off'
                  ? { links: false }
                  : { links: true, linkService: e.target.value as LyricsLook['linkService'] },
              )
            }
          >
            {LINK_SERVICES.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
            <option value="off">Nothing (no links)</option>
          </select>
        </div>
      </section>

      {server && (
        <section className="ls">
          <h3>Finding lyrics</h3>
          <Check
            checked={server.online}
            onChange={(on) => onServer({ online: on })}
            hint="Sends song titles, artists and lengths to lrclib.net, and titles and artists to YouTube Music."
          >
            Look up lyrics online
          </Check>
          <div className="ls-select">
            <label htmlFor="ls-chinese">Chinese lyrics</label>
            <select
              id="ls-chinese"
              value={server.chinese ?? 'as_found'}
              onChange={(e) => onServer({ chinese: e.target.value as ServerSettings['chinese'] })}
            >
              <option value="as_found">As found</option>
              <option value="traditional">Traditional</option>
              <option value="simplified">Simplified</option>
            </select>
          </div>
          <ClearLyrics onClear={onClear} />
        </section>
      )}

      <section className="ls">
        <details className="ls-more">
          <summary>More options</summary>
          <Check
            checked={look.peek}
            onChange={(peek) => set({ peek })}
            hint="Lyrics turn clear in a small circle around the pointer."
          >
            See through lyrics at the pointer
          </Check>
          {server && (
            <Check
              checked={server.hide_fullscreen}
              onChange={(hide_fullscreen) => onServer({ hide_fullscreen })}
            >
              Hide when an app is full screen
            </Check>
          )}
          <Choice
            legend="Between verses"
            options={[
              { value: 'melody', label: 'Note and bar' },
              { value: 'dots', label: 'Dots' },
              { value: 'none', label: 'Nothing' },
            ]}
            value={look.breaks}
            onChange={(breaks) => set({ breaks })}
          />
          {look.card.cover && (
            <Choice
              legend="Song card opens"
              options={[
                { value: 'click', label: 'On click' },
                { value: 'hover', label: 'On hover' },
              ]}
              value={look.cardOnHover ? 'hover' : 'click'}
              onChange={(v) => set({ cardOnHover: v === 'hover' })}
            />
          )}
        </details>
      </section>
    </>
  );
}

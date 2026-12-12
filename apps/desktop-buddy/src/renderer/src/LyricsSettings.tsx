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
  type MultiLineDesign,
} from '@shared/lyricsLook';
import type { LyricsPreviewState, LyricsSettings as ServerSettings } from '@shared/types';
import './lyrics-settings.css';

interface Option<T extends string | number> {
  value: T;
  label: string;
}

/** A row of choices that reads as one control: radio buttons, so arrow keys move between them. */
function Choice<T extends string | number>({
  legend,
  options,
  value,
  onChange,
  wide = false,
}: {
  legend: string;
  options: readonly Option<T>[];
  value: T;
  onChange: (value: T) => void;
  wide?: boolean;
}) {
  const name = useId();
  return (
    <fieldset className={`ls-field${wide ? ' wide' : ''}`}>
      <legend>{legend}</legend>
      <div className="ls-seg">
        {options.map((o) => (
          <label key={o.value}>
            <input
              type="radio"
              name={name}
              checked={value === o.value}
              onChange={() => onChange(o.value)}
            />
            <span>{o.label}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function Check({
  checked,
  onChange,
  children,
  hint,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  children: ReactNode;
  hint?: ReactNode;
}) {
  const hintId = useId();
  return (
    <div className="ls-check">
      <label>
        <input
          type="checkbox"
          checked={checked}
          onChange={(e) => onChange(e.target.checked)}
          aria-describedby={hint ? hintId : undefined}
        />
        <span>{children}</span>
      </label>
      {hint && (
        <p id={hintId} className="ls-hint">
          {hint}
        </p>
      )}
    </div>
  );
}

function Slider({
  label,
  value,
  range,
  step,
  onChange,
}: {
  label: string;
  value: number;
  range: readonly [number, number];
  step: number;
  onChange: (value: number) => void;
}) {
  const id = useId();
  return (
    <div className="ls-slider">
      <label htmlFor={id}>
        {label} <output htmlFor={id}>{value}%</output>
      </label>
      <input
        id={id}
        type="range"
        min={range[0]}
        max={range[1]}
        step={step}
        value={value}
        aria-valuetext={`${value}%`}
        onChange={(e) => onChange(Number(e.target.value))}
      />
    </div>
  );
}

// ---------- design pictures ----------

const FACE = <rect className="ls-face" x="40" y="40" width="16" height="16" rx="3" />;

const PICTURES: Record<LyricsDesign, ReactNode> = {
  island: (
    <>
      <rect className="ls-screen" x="2" y="2" width="92" height="56" rx="4" />
      <rect className="ls-fill" x="28" y="7" width="40" height="8" rx="4" />
    </>
  ),
  captions: (
    <>
      <rect className="ls-screen" x="2" y="2" width="92" height="56" rx="4" />
      <rect className="ls-fill" x="14" y="39" width="54" height="5" rx="2.5" />
      <rect className="ls-soft" x="30" y="47" width="52" height="4" rx="2" />
    </>
  ),
  stack: (
    <>
      <rect className="ls-tint" x="20" y="4" width="56" height="32" rx="5" />
      <rect className="ls-soft" x="32" y="9" width="32" height="3" rx="1.5" />
      <rect className="ls-fill" x="26" y="16" width="44" height="5" rx="2.5" />
      <rect className="ls-soft" x="30" y="25" width="36" height="3" rx="1.5" />
      {FACE}
    </>
  ),
  bubble: (
    <>
      <rect className="ls-tint" x="22" y="6" width="52" height="26" rx="9" />
      <path className="ls-tint" d="M44 32h8l-4 5z" />
      <rect className="ls-fill" x="30" y="13" width="36" height="5" rx="2.5" />
      <rect className="ls-soft" x="36" y="23" width="24" height="3" rx="1.5" />
      {FACE}
    </>
  ),
  columns: (
    <>
      <rect className="ls-tint" x="30" y="2" width="36" height="34" rx="4" />
      <rect className="ls-fill" x="54" y="6" width="5" height="26" rx="2.5" />
      <rect className="ls-soft" x="46" y="6" width="4" height="20" rx="2" />
      <rect className="ls-soft" x="38" y="6" width="4" height="23" rx="2" />
      {FACE}
    </>
  ),
};

const DESIGN_NAMES: Option<LyricsDesign>[] = [
  { value: 'island', label: 'Island' },
  { value: 'captions', label: 'Captions' },
  { value: 'stack', label: 'Stack' },
  { value: 'bubble', label: 'Bubble' },
  { value: 'columns', label: 'Vertical' },
];

function DesignTiles({
  value,
  onChange,
}: {
  value: LyricsDesign;
  onChange: (d: LyricsDesign) => void;
}) {
  const name = useId();
  return (
    <fieldset className="ls-field wide">
      {/* The section heading above says it; screen readers still hear the group name. */}
      <legend className="visually-hidden">Design</legend>
      <div className="ls-tiles">
        {DESIGN_NAMES.map((d) => (
          <label key={d.value} className="ls-tile">
            <input
              type="radio"
              name={name}
              checked={value === d.value}
              onChange={() => onChange(d.value)}
            />
            <svg viewBox="0 0 96 60" aria-hidden="true">
              {PICTURES[d.value]}
            </svg>
            <span>{d.label}</span>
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
  { value: 'her', label: 'Beside her' },
];

const CAPTION_PLACES: Option<LyricsLook['captionsPlace']>[] = [
  { value: 'bottom', label: 'Bottom' },
  { value: 'top', label: 'Top' },
];

const THEMES: Option<LyricsLook['theme']>[] = [
  { value: 'dark', label: 'Dark' },
  { value: 'light', label: 'Light' },
  { value: 'glass', label: 'Glass' },
  { value: 'candy', label: 'Candy' },
  { value: 'pixel', label: 'Pixel' },
];

const BACKDROPS: Option<LyricsLook['backdrop']>[] = [
  { value: 'solid', label: 'Solid' },
  { value: 'translucent', label: 'Translucent' },
  { value: 'none', label: 'Text only' },
  { value: 'custom', label: 'Custom' },
];

const CARD_FIELDS: { key: keyof LyricsCardFields; label: string }[] = [
  { key: 'cover', label: 'Cover art' },
  { key: 'artist', label: 'Artist' },
  { key: 'album', label: 'Album' },
  { key: 'year', label: 'Year' },
  { key: 'player', label: 'Playing in' },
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
    : 'Shows a short sample song with these settings.';
}

function timingText(ms: number): string {
  return ms === 0 ? 'as the player reports' : `${secondsText(ms)} ${ms > 0 ? 'earlier' : 'later'}`;
}

/**
 * The lyrics part of settings: how they look (saved with the buddy, applied on the
 * desktop as it changes) and how Jarvis finds them (saved in Jarvis).
 */
export function LyricsSettings({
  look,
  onLook,
  server,
  serverProblem,
  onServer,
  onOffset,
  onClear,
}: {
  look: LyricsLook;
  onLook: (next: LyricsLook) => void;
  server: ServerSettings | null;
  serverProblem: string;
  onServer: (patch: Partial<ServerSettings>) => void;
  onOffset: (ms: number) => void;
  onClear: () => void;
}) {
  const previewing = usePreview();
  const set = (patch: Partial<LyricsLook>) => onLook({ ...look, ...patch });
  const multi: MultiLineDesign | null = look.design === 'island' ? null : look.design;
  const card = (key: keyof LyricsCardFields, on: boolean) =>
    set({ card: { ...look.card, [key]: on } });
  const online = server?.online ?? false;
  const needsOnline = look.card.year && server !== null && !online;

  return (
    <div className="ls">
      {server && (
        <Check checked={server.show} onChange={(show) => onServer({ show })}>
          Show lyrics while music plays
        </Check>
      )}

      <h3>Design</h3>
      <DesignTiles value={look.design} onChange={(design) => set({ design })} />
      {look.design === 'island' && (
        <Choice
          legend="Where"
          options={ISLAND_PLACES}
          value={look.islandPlace}
          onChange={(islandPlace) => set({ islandPlace })}
          wide
        />
      )}
      {look.design === 'captions' && (
        <>
          <Choice
            legend="Where"
            options={CAPTION_PLACES}
            value={look.captionsPlace}
            onChange={(captionsPlace) => set({ captionsPlace })}
          />
          <Choice
            legend="Sung words fill"
            options={[
              { value: 'words', label: 'Word by word' },
              { value: 'smooth', label: 'Smoothly' },
            ]}
            value={look.fill}
            onChange={(fill) => set({ fill })}
          />
        </>
      )}
      {multi && (
        <Choice
          legend="Lines"
          options={range(...LINE_RANGE[multi])}
          value={look.lines[multi]}
          onChange={(n) => set({ lines: { ...look.lines, [multi]: n } })}
        />
      )}
      <div className="ls-preview">
        <button type="button" onClick={() => window.buddy.lyrics.preview(!previewing.on)}>
          {previewing.on ? 'Stop preview' : 'Preview'}
        </button>
        <p className="ls-hint" role="status">
          {previewText(previewing)}
        </p>
      </div>

      <h3>Style</h3>
      <Choice
        legend="Colours"
        options={THEMES}
        value={look.theme}
        onChange={(theme) => set({ theme })}
        wide
      />
      <Choice
        legend="Background"
        options={BACKDROPS}
        value={look.backdrop}
        onChange={(backdrop) => set({ backdrop })}
        wide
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
      />
      <Check
        checked={look.peek}
        onChange={(peek) => set({ peek })}
        hint="The lyrics turn clear in a small circle round the pointer."
      >
        Show what is under the pointer
      </Check>

      <h3>Song details</h3>
      <Check checked={look.title} onChange={(title) => set({ title })}>
        Song title with the lyrics
      </Check>
      <fieldset className="ls-field wide">
        <legend>On the song card</legend>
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
            ? 'Click the song’s picture next to the lyrics to open its card.'
            : 'With cover art off, no picture shows next to the lyrics. Open the card from her right-click menu: Lyrics, then Song details.'}
        </p>
        {needsOnline && (
          <p className="ls-hint ls-warn">The year needs online lookup, under Finding lyrics.</p>
        )}
      </fieldset>
      <Check
        checked={look.links}
        onChange={(links) => set({ links })}
        hint="The title, artist and album on the song card open their pages."
      >
        Song links
      </Check>

      <details className="ls-more">
        <summary>More options</summary>
        <Choice
          legend="Highlight"
          options={[
            { value: 'auto', label: 'Auto' },
            { value: 'cyan', label: 'Cyan' },
            { value: 'pink', label: 'Pink' },
            { value: 'gold', label: 'Gold' },
          ]}
          value={look.highlight}
          onChange={(highlight) => set({ highlight })}
          wide
        />
        <Choice
          legend="Between verses"
          options={[
            { value: 'melody', label: 'Note and bar' },
            { value: 'dots', label: 'Dots' },
            { value: 'none', label: 'Nothing' },
          ]}
          value={look.breaks}
          onChange={(breaks) => set({ breaks })}
          wide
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
        <div className="ls-select">
          <label htmlFor="ls-links">Song links open in</label>
          <select
            id="ls-links"
            value={look.linkService}
            disabled={!look.links}
            onChange={(e) => set({ linkService: e.target.value as LyricsLook['linkService'] })}
          >
            {LINK_SERVICES.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
        </div>
        {placedOnScreen(look) && (
          <Choice
            legend="Screen"
            options={[
              { value: 'her', label: 'Where she is' },
              { value: 'main', label: 'Main screen' },
            ]}
            value={look.screen}
            onChange={(screen) => set({ screen })}
          />
        )}
      </details>

      <h3>Finding lyrics</h3>
      {!server && <p className="ls-hint">{serverProblem || 'Loading...'}</p>}
      {server && (
        <>
          <Check
            checked={server.online}
            onChange={(on) => onServer({ online: on })}
            hint="Sends the song's title, artist and length to lrclib.net once per song, and its title and artist to YouTube Music when lrclib.net has no timed lyrics. The song card asks YouTube Music for the song's page and year."
          >
            Look up lyrics online
          </Check>
          <div className="ls-slider">
            <label htmlFor="ls-timing">
              Timing for all songs{' '}
              <output htmlFor="ls-timing">{timingText(server.global_offset_ms)}</output>
            </label>
            <div className="ls-ends">
              <span aria-hidden="true">Earlier</span>
              {/* Left shows lines earlier, so the slider holds the offset's opposite. */}
              <input
                id="ls-timing"
                type="range"
                min={-1000}
                max={1000}
                step={100}
                value={-server.global_offset_ms}
                aria-valuetext={timingText(server.global_offset_ms)}
                onChange={(e) => onOffset(-Number(e.target.value))}
              />
              <span aria-hidden="true">Later</span>
            </div>
            <p className="ls-hint">
              Move it earlier if lyrics run behind, for example with Bluetooth headphones.
            </p>
          </div>
          <Check
            checked={server.hide_fullscreen}
            onChange={(hide_fullscreen) => onServer({ hide_fullscreen })}
          >
            Hide when an app is full screen
          </Check>
          <div className="ls-select">
            <label htmlFor="ls-chinese">Chinese lyrics</label>
            <select
              id="ls-chinese"
              value={server.chinese ?? 'as_found'}
              onChange={(e) => onServer({ chinese: e.target.value as ServerSettings['chinese'] })}
            >
              <option value="as_found">As found</option>
              <option value="traditional">Traditional characters</option>
              <option value="simplified">Simplified characters</option>
            </select>
          </div>
          <div className="ls-clear">
            <button type="button" onClick={onClear}>
              Clear saved lyrics
            </button>
            <p className="ls-hint">Also forgets each song&apos;s timing and hidden songs.</p>
          </div>
        </>
      )}
    </div>
  );
}

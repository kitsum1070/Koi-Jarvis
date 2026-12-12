import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
  type RefObject,
} from 'react';
import {
  cssTiming,
  readsDownwards,
  rowsAround,
  type LyricMoment,
  type TimedLine,
} from '@shared/lyrics';
import {
  linesShown,
  linkServiceFor,
  lookAlpha,
  playerText,
  screenSpot,
  SERVICE_NAMES,
  songLink,
  sourceText,
  type LinkKind,
  type LyricsLook,
} from '@shared/lyricsLook';
import type { SongDetails } from '@shared/types';
import { lineLang, useCover, type Lyrics } from './Lyrics';

/** Parts of the lyrics that take the mouse; everywhere else clicks go to what is under them. */
export const LYRICS_INTERACTIVE = '.ly-handle, .ly-card';

/** Room the slot beside her may take at most (see herSlotSize). */
const HER_MAX_HEIGHT = 236;
/** Vertical columns need more height, or every line wraps. */
const HER_MAX_COLUMNS = 300;
/** Width of a line's column, in ems, when the vertical design runs a song across. */
const ACROSS_COLUMN_EM = 6.5;
/** Stands in for a break's note and bar when sizing a background. */
const BREAK_ROOM = ' '.repeat(4);

// ---------- text ----------

const CJK = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}ー、。，！？]/u;

/** Words, and single CJK characters, each with its own share of the line's time. */
export function tokens(text: string): string[] {
  const out: string[] = [];
  let word = '';
  for (const ch of text) {
    if (CJK.test(ch)) {
      if (word) out.push(word);
      word = '';
      out.push(ch);
    } else if (ch === ' ' || ch === '　') {
      out.push(word + ch);
      word = '';
    } else {
      word += ch;
    }
  }
  if (word) out.push(word);
  return out;
}

const weight = (t: string) => (t.trim() ? (CJK.test(t) ? 1 : 0.5 + t.trim().length * 0.15) : 0.4);

/** When each token starts being sung, as a share of the line (the last tenth is held). */
export function tokenStarts(parts: readonly string[]): number[] {
  const total = parts.reduce((a, t) => a + weight(t), 0) || 1;
  let acc = 0;
  return parts.map((t) => {
    const at = (acc / total) * 0.9;
    acc += weight(t);
    return at;
  });
}

/**
 * A line whose sung part lights up word by word. Each word's moment is a CSS
 * animation delay from the moment drawn, so nothing runs per frame. Callers key
 * it by the playback anchor, so a seek or a correction draws the words afresh.
 */
function Sung({ line, moment }: { line: TimedLine; moment: LyricMoment }) {
  const parts = tokens(line.text);
  const starts = tokenStarts(parts);
  const span = line.endMs - line.startMs;
  return (
    <span className="ly-sung">
      {parts.map((part, i) => {
        const { delayMs } = cssTiming(line.startMs + starts[i]! * span, 0, moment.t, moment.rate);
        return (
          <span key={i} className="ly-tk" style={{ animationDelay: `${delayMs}ms` }}>
            {part}
          </span>
        );
      })}
    </span>
  );
}

/** A captions line swept by colour from its start to its end. */
function Swept({ line, moment }: { line: TimedLine; moment: LyricMoment }) {
  const { durationMs, delayMs } = cssTiming(line.startMs, line.endMs, moment.t, moment.rate);
  return (
    <span className="ly-swept">
      <span className="ly-swept-base">{line.text}</span>
      <span
        className="ly-swept-fill"
        aria-hidden="true"
        style={{ animationDuration: `${durationMs * 0.95}ms`, animationDelay: `${delayMs}ms` }}
      >
        {line.text}
      </span>
    </span>
  );
}

function NoteIcon({ className = '' }: { className?: string }) {
  return (
    <svg className={`ly-note ${className}`} viewBox="0 0 24 24" aria-hidden="true">
      <path d="M8.2 6.4 20 3.2v3.3L8.2 9.7z M7 6.6h1.9v11.2H7z M18.1 3.6H20v11.2h-1.9z" />
      <ellipse cx="5.4" cy="17.9" rx="3.1" ry="2.3" transform="rotate(-22 5.4 17.9)" />
      <ellipse cx="16.5" cy="14.9" rx="3.1" ry="2.3" transform="rotate(-22 16.5 14.9)" />
    </svg>
  );
}

/** What shows while nobody sings: a note with a bar filling until the next line, or dots. */
function BreakMark({ look, moment }: { look: LyricsLook; moment: LyricMoment }) {
  const pause = moment.pause;
  if (!pause || look.breaks === 'none') return null;
  if (look.breaks === 'dots') {
    const span = pause.toMs - pause.fromMs;
    return (
      <span className="ly-dots" aria-hidden="true">
        {[0.25, 0.5, 0.75].map((share) => {
          const { delayMs } = cssTiming(pause.fromMs + share * span, 0, moment.t, moment.rate);
          return <i key={share} style={{ animationDelay: `${delayMs}ms` }} />;
        })}
      </span>
    );
  }
  const { durationMs, delayMs } = cssTiming(pause.fromMs, pause.toMs, moment.t, moment.rate);
  return (
    <span className="ly-melody" aria-hidden="true">
      <NoteIcon className="sway" />
      <span className="ly-bar">
        <i style={{ animationDuration: `${durationMs}ms`, animationDelay: `${delayMs}ms` }} />
      </span>
    </span>
  );
}

// ---------- the song's picture and card ----------

interface Card {
  open: boolean;
  /** The song's picture shows beside the lyrics; with cover art off, nothing does. */
  picture: boolean;
  toggle: () => void;
  close: () => void;
  hover: (inside: boolean) => void;
}

/** The song's picture (or a note), which opens its card. */
function Handle({ cover, card, small = false }: { cover: string; card: Card; small?: boolean }) {
  if (!card.picture) return null;
  return (
    <button
      type="button"
      className={`ly-handle${small ? ' small' : ''}${cover ? ' has-cover' : ''}`}
      aria-label="Song details"
      aria-expanded={card.open}
      onClick={card.toggle}
      onPointerEnter={() => card.hover(true)}
      onPointerLeave={() => card.hover(false)}
    >
      {cover ? <img src={cover} alt="" draggable={false} /> : <NoteIcon />}
    </button>
  );
}

function Linked({
  url,
  children,
  className,
}: {
  url: string | null;
  children: ReactNode;
  className?: string;
}) {
  if (!url) return <span className={className}>{children}</span>;
  return (
    <a
      className={className}
      href={url}
      onClick={(e) => {
        e.preventDefault();
        window.buddy.lyrics.open(url);
      }}
    >
      {children}
    </a>
  );
}

/** The song's details, with links into a music service and the lyrics' timing. */
function SongCard({
  lyrics,
  look,
  cover,
  details,
  card,
}: {
  lyrics: Lyrics;
  look: LyricsLook;
  cover: string;
  details: SongDetails | null;
  card: Card;
}) {
  const track = lyrics.view.track;
  if (!track) return null;
  const service = linkServiceFor(look, track);
  const preview = track.source === 'preview';
  const links = look.links && !preview;
  const link = (kind: LinkKind) => (links ? songLink(service, kind, track, details) : null);
  const known = details && details.key === track.key ? details : null;
  const album = look.card.album ? known?.album || track.album : '';
  const year = look.card.year ? (known?.year ?? '') : '';
  const player = look.card.player ? playerText(track) : '';
  const source = look.card.source ? sourceText(lyrics.view.lyrics.provider) : '';
  const timed = lyrics.mode === 'lines' && !preview;
  return (
    <div
      className="ly-card"
      role="group"
      aria-label="Song details"
      onPointerEnter={() => card.hover(true)}
      onPointerLeave={() => card.hover(false)}
    >
      <button type="button" className="ly-card-close" aria-label="Close" onClick={card.close}>
        <svg viewBox="0 0 16 16" aria-hidden="true">
          <path d="M4 4l8 8M12 4l-8 8" />
        </svg>
      </button>
      <div className="ly-card-main">
        {look.card.cover && cover && <img className="ly-card-cover" src={cover} alt="" />}
        <div className="ly-card-text">
          <Linked className="ly-card-title" url={link('song')}>
            {track.title}
          </Linked>
          {look.card.artist && track.artist && (
            <Linked className="ly-card-line" url={link('artist')}>
              {track.artist}
            </Linked>
          )}
          {(album || year) && (
            <span className="ly-card-line soft">
              {album && <Linked url={link('album')}>{album}</Linked>}
              {album && year && ' · '}
              {year}
            </span>
          )}
          {player && <span className="ly-card-line soft">{player}</span>}
          {source && <span className="ly-card-line soft">{source}</span>}
        </div>
      </div>
      {(timed || links || preview) && (
        <div className="ly-card-foot">
          {links && <span className="ly-card-note">Links open in {SERVICE_NAMES[service]}</span>}
          {preview && (
            <span className="ly-card-timing">
              <button type="button" onClick={() => window.buddy.lyrics.preview(false)}>
                Stop preview
              </button>
            </span>
          )}
          {timed && (
            <span className="ly-card-timing">
              <button
                type="button"
                onClick={() => window.buddy.lyrics.nudge(1)}
                title="Show this song's lyrics 0.5 s earlier"
              >
                Earlier
              </button>
              <button
                type="button"
                onClick={() => window.buddy.lyrics.nudge(-1)}
                title="Show this song's lyrics 0.5 s later"
              >
                Later
              </button>
            </span>
          )}
        </div>
      )}
    </div>
  );
}

/**
 * Whether the card is open. A click on the picture opens and closes it (or resting
 * on the picture, if the look says so); it closes by itself when the song changes,
 * when the lyrics go, and a while after the pointer has left it.
 */
function useCard(lyrics: Lyrics, look: LyricsLook): Card {
  const [open, setOpen] = useState(false);
  const inside = useRef(false);
  const timer = useRef<number | undefined>(undefined);
  const key = lyrics.view.track?.key ?? '';
  const showing = lyrics.mode !== null;
  const linger = look.cardOnHover ? 400 : 8000;

  useEffect(() => {
    setOpen(false);
  }, [key, showing]);

  // Her menu's "Song details".
  useEffect(() => window.buddy.lyrics.onCard(() => setOpen(true)), []);

  const closeLater = () => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      if (!inside.current) setOpen(false);
    }, linger);
  };
  useEffect(() => {
    if (open && !inside.current) closeLater();
    return () => window.clearTimeout(timer.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  return {
    open: open && showing,
    picture: look.card.cover,
    toggle: () => setOpen((o) => !o),
    close: () => setOpen(false),
    hover: (now: boolean) => {
      inside.current = now;
      if (now) {
        window.clearTimeout(timer.current);
        if (look.cardOnHover) setOpen(true);
      } else if (open || look.cardOnHover) {
        closeLater();
      }
    },
  };
}

/** The song's year and pages, asked for once the card opens and only if it uses them. */
function useDetails(open: boolean, key: string, wanted: boolean): SongDetails | null {
  const [details, setDetails] = useState<SongDetails | null>(null);
  useEffect(() => {
    if (!open || !wanted || !key || key === 'preview' || details?.key === key) return;
    let live = true;
    void window.buddy.lyrics.details().then((d) => {
      if (live && d) setDetails(d);
    });
    return () => {
      live = false;
    };
  }, [open, wanted, key, details?.key]);
  return details && details.key === key ? details : null;
}

/**
 * The see-through spot: while the pointer is over the lyrics (not their picture or
 * card), a soft round hole follows it, so whatever is underneath shows through.
 * Mouse moves arrive even while clicks go through the window, so it needs no click.
 * When the background changes size under a still pointer, the spot is placed again
 * so it stays under the pointer.
 */
function usePeek(surface: RefObject<HTMLElement | null>, enabled: boolean, design: string) {
  useEffect(() => {
    const el = surface.current;
    if (!enabled || !el) return;
    let pointer: { x: number; y: number } | null = null;
    const clear = () => el.classList.remove('peeking');
    const place = (target: Element | null) => {
      if (!pointer) return;
      const box = el.getBoundingClientRect();
      const over =
        pointer.x >= box.left &&
        pointer.x <= box.right &&
        pointer.y >= box.top &&
        pointer.y <= box.bottom &&
        !target?.closest(LYRICS_INTERACTIVE);
      if (!over) {
        clear();
        return;
      }
      el.style.setProperty('--peek-x', `${pointer.x - box.left}px`);
      el.style.setProperty('--peek-y', `${pointer.y - box.top}px`);
      el.classList.add('peeking');
    };
    const onMove = (e: MouseEvent) => {
      pointer = { x: e.clientX, y: e.clientY };
      place(e.target instanceof Element ? e.target : null);
    };
    const forget = () => {
      pointer = null;
      clear();
    };
    const onLeave = (e: MouseEvent) => {
      if (!e.relatedTarget) forget();
    };
    const resized = new ResizeObserver(() => {
      if (pointer) place(document.elementFromPoint(pointer.x, pointer.y));
    });
    resized.observe(el);
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseout', onLeave);
    window.addEventListener('blur', forget);
    return () => {
      forget();
      resized.disconnect();
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseout', onLeave);
      window.removeEventListener('blur', forget);
    };
  }, [surface, enabled, design]);
}

/**
 * The background's width follows the text it holds, so a short line gets a small
 * background. It grows at once but shrinks only when the text is clearly shorter,
 * so it does not twitch from line to line. `measure` holds the text unwrapped.
 */
function useFitWidth(
  measure: RefObject<HTMLElement | null>,
  chrome: number,
  max: number,
  text: string,
): number | undefined {
  const [width, setWidth] = useState<number | undefined>(undefined);
  useLayoutEffect(() => {
    const el = measure.current;
    if (!el) return;
    const wanted = Math.min(max, Math.ceil(el.offsetWidth + chrome));
    setWidth((now) =>
      now === undefined || now > max || wanted > now || wanted < now * 0.8 ? wanted : now,
    );
  }, [measure, max, chrome, text]);
  return width;
}

/**
 * Rows that stay from one line to the next glide to their new place instead of
 * jumping (each child's `data-k` names it). Layout positions are compared, so a
 * row's own scale does not count as a move.
 */
function useGlide(box: RefObject<HTMLElement | null>, step: string) {
  const last = useRef(new Map<string, { x: number; y: number }>());
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const now = new Map<string, { x: number; y: number }>();
    for (const child of Array.from(el.children)) {
      if (!(child instanceof HTMLElement) || !child.dataset['k']) continue;
      const at = { x: child.offsetLeft, y: child.offsetTop };
      const was = last.current.get(child.dataset['k']);
      now.set(child.dataset['k'], at);
      if (!was || still || (was.x === at.x && was.y === at.y)) continue;
      child.animate([{ translate: `${was.x - at.x}px ${was.y - at.y}px` }, { translate: '0 0' }], {
        duration: 420,
        easing: 'cubic-bezier(0.2, 0, 0, 1)',
      });
    }
    last.current = now;
  }, [box, step]);
}

// ---------- the designs ----------

export interface HerSlot {
  left: number;
  top: number;
  width: number;
  height: number;
  below: boolean;
}

interface DesignProps {
  lyrics: Lyrics;
  look: LyricsLook;
  cover: string;
  card: Card;
  surface: RefObject<HTMLDivElement | null>;
  /** Changes with each playback anchor; keys what CSS times, so it restarts in step. */
  anchor: string;
  /** Beside her: the slot she keeps for the lyrics, and whether it is under her. */
  slot: HerSlot | null;
  /** On the screen, the open card, which the design puts beside itself. */
  cardNode: ReactNode;
}

function lineText(lyrics: Lyrics, index: number): string {
  return lyrics.lines[index]?.text ?? '';
}

function langOf(lyrics: Lyrics, index: number): string | undefined {
  return lineLang(lyrics.view.lyrics.lang, lineText(lyrics, index)) || undefined;
}

function slotStyle(slot: HerSlot | null): CSSProperties | undefined {
  return slot
    ? { left: slot.left, top: slot.top, width: slot.width, height: slot.height }
    : undefined;
}

/** The line at the heart of a one-line design: being sung, a break, or the line just sung. */
function focusIndex(m: LyricMoment): number {
  return m.index >= 0 ? m.index : m.pause ? -1 : m.last;
}

function Focus({ lyrics, look, anchor }: { lyrics: Lyrics; look: LyricsLook; anchor: string }) {
  const { moment, lines } = lyrics;
  if (lyrics.mode === 'song') return <span className="ly-done">{lyrics.view.track?.title}</span>;
  if (moment.index >= 0) return <Sung key={anchor} line={lines[moment.index]!} moment={moment} />;
  if (moment.pause) return <BreakMark look={look} moment={moment} />;
  if (moment.last >= 0) return <span className="ly-done">{lines[moment.last]!.text}</span>;
  return <span className="ly-done">{lyrics.view.track?.title}</span>;
}

/** The text a one-line design sizes its background to. */
function focusText(lyrics: Lyrics): string {
  const at = focusIndex(lyrics.moment);
  if (lyrics.mode === 'song' || (at < 0 && !lyrics.moment.pause))
    return lyrics.view.track?.title ?? '';
  return at >= 0 ? lineText(lyrics, at) : BREAK_ROOM;
}

function Island({ lyrics, look, cover, card, surface, anchor, slot, cardNode }: DesignProps) {
  const measure = useRef<HTMLSpanElement>(null);
  const track = lyrics.view.track!;
  const at = focusIndex(lyrics.moment);
  const main = focusText(lyrics);
  const s = look.size / 100;
  const showTitle = look.title && lyrics.mode === 'lines';
  const max = Math.min(slot ? slot.width : 10_000, Math.round(460 * s));
  const width = useFitWidth(
    measure,
    card.picture ? Math.round(28 * s) + 44 : 44,
    max,
    `${main}|${showTitle ? track.title : ''}`,
  );
  const spot = slot ? (slot.below ? 'her-below' : 'her') : (screenSpot(look) ?? 'top');
  return (
    <div className={`ly-island spot-${spot}`} style={slotStyle(slot)}>
      <div
        ref={surface}
        className={`ly-surface ly-pill${card.picture ? '' : ' no-pic'}`}
        style={{ width }}
      >
        <Handle cover={cover} card={card} />
        <div className="ly-pill-text ly-txt" aria-hidden="true">
          {showTitle && <span className="ly-small">{track.title}</span>}
          <div
            key={lyrics.mode === 'lines' ? at : 'song'}
            className="ly-main"
            lang={lyrics.mode === 'lines' && at >= 0 ? langOf(lyrics, at) : undefined}
          >
            <Focus lyrics={lyrics} look={look} anchor={anchor} />
          </div>
        </div>
        <span ref={measure} className="ly-measure" aria-hidden="true">
          <span className="ly-main">{main}</span>
          {showTitle && <span className="ly-small">{track.title}</span>}
        </span>
      </div>
      {cardNode}
    </div>
  );
}

function Captions({ lyrics, look, cover, card, surface, anchor, cardNode }: DesignProps) {
  const { moment, lines } = lyrics;
  const n = look.lines.captions;
  const spot = screenSpot(look) ?? 'bottom';
  const track = lyrics.view.track!;
  const titleCard = lyrics.mode === 'song' || (look.title && (moment.pause?.intro ?? false));
  const base =
    moment.index >= 0 ? moment.index : moment.pause ? moment.next : Math.max(0, moment.last);
  const shown = n === 1 ? [base] : [base, base + 1].filter((i) => i < lines.length);
  const rowOf = (i: number) => (n === 1 ? 0 : i % 2);
  const measure = useRef<HTMLDivElement>(null);
  const texts = titleCard ? [track.title, track.artist] : shown.map((i) => lineText(lyrics, i));
  const s = look.size / 100;
  const width = useFitWidth(
    measure,
    card.picture ? Math.round(26 * s) + 52 : 48,
    10_000,
    texts.join('\n'),
  );
  return (
    <div className={`ly-captions spot-${spot} rows-${n}`}>
      <div
        ref={surface}
        className={`ly-surface ly-band${card.picture ? '' : ' no-pic'}`}
        style={{ width }}
      >
        <Handle small cover={cover} card={card} />
        {titleCard ? (
          <div className="ly-cap-title ly-txt" aria-hidden="true">
            {lyrics.mode === 'song' && <NoteIcon className="sway" />}
            <span className="ly-cap-t1">{track.title}</span>
            {track.artist && <span className="ly-cap-t2">{track.artist}</span>}
          </div>
        ) : (
          <div className="ly-cap-rows ly-txt" aria-hidden="true">
            {[0, 1].slice(0, n).map((r) => {
              const i = shown.find((x) => rowOf(x) === r);
              const line = i === undefined ? undefined : lines[i];
              return (
                <div key={r} className={`ly-cap-row r${r}`}>
                  {line && i !== undefined && (
                    <div
                      key={i}
                      className={`ly-cap-line ${i === moment.index ? 'current' : i <= moment.last ? 'past' : 'next'}`}
                      lang={langOf(lyrics, i)}
                    >
                      {moment.pause && i === moment.next && (
                        <BreakMark look={look} moment={moment} />
                      )}
                      {i !== moment.index ? (
                        <span className={i <= moment.last ? 'ly-done' : 'ly-wait'}>
                          {line.text}
                        </span>
                      ) : look.fill === 'smooth' ? (
                        <Swept key={anchor} line={line} moment={moment} />
                      ) : (
                        <Sung key={anchor} line={line} moment={moment} />
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
        <div ref={measure} className="ly-measure" aria-hidden="true">
          {texts.map((t, i) => (
            <div key={i} className={titleCard ? 'ly-cap-t1' : 'ly-cap-line'}>
              {t}
            </div>
          ))}
        </div>
      </div>
      {cardNode}
    </div>
  );
}

function Stack({ lyrics, look, cover, card, surface, anchor, slot }: DesignProps) {
  const measure = useRef<HTMLDivElement>(null);
  const n = look.lines.stack;
  const track = lyrics.view.track!;
  const rows =
    lyrics.mode === 'lines' ? rowsAround(lyrics.lines, lyrics.moment, n, n >= 3 ? 1 : 0) : [];
  const texts = rows.map((r) => (r.kind === 'line' ? lineText(lyrics, r.index) : BREAK_ROOM));
  if (lyrics.mode === 'song') texts.push(`${BREAK_ROOM} ${track.title}`);
  const glide = useRef<HTMLDivElement>(null);
  useGlide(glide, rows.map((r) => (r.kind === 'line' ? r.index : `b${r.before}`)).join());
  const width = useFitWidth(measure, 38, slot?.width ?? 360, `${texts.join('\n')}|${look.title}`);
  return (
    <div className={`ly-stack${slot?.below ? ' below' : ''}`} style={slotStyle(slot)}>
      <div ref={surface} className="ly-surface ly-panel" style={{ width }}>
        {(card.picture || look.title) && (
          <div className="ly-head">
            <Handle small cover={cover} card={card} />
            {look.title && (
              <span className="ly-small ly-txt" aria-hidden="true">
                {track.title}
              </span>
            )}
          </div>
        )}
        <div ref={glide} className="ly-rows ly-txt" aria-hidden="true">
          {lyrics.mode === 'song' ? (
            <div className="ly-row current ly-song">
              <NoteIcon className="sway" />
              <span>{track.title}</span>
            </div>
          ) : (
            rows.map((r) =>
              r.kind === 'break' ? (
                <div key={`b${r.before}`} data-k={`b${r.before}`} className="ly-row current ly-brk">
                  <BreakMark look={look} moment={lyrics.moment} />
                </div>
              ) : (
                <div
                  key={r.index}
                  data-k={r.index}
                  className={`ly-row ${r.state}`}
                  lang={langOf(lyrics, r.index)}
                >
                  {r.state === 'current' ? (
                    <Sung key={anchor} line={lyrics.lines[r.index]!} moment={lyrics.moment} />
                  ) : (
                    lineText(lyrics, r.index)
                  )}
                </div>
              ),
            )
          )}
        </div>
        <div ref={measure} className="ly-measure" aria-hidden="true">
          {texts.map((t, i) => (
            <div key={i} className="ly-row current">
              {t}
            </div>
          ))}
          {look.title && <div className="ly-small">{track.title}</div>}
        </div>
      </div>
    </div>
  );
}

function Bubble({ lyrics, look, cover, card, surface, anchor, slot }: DesignProps) {
  const measure = useRef<HTMLSpanElement>(null);
  const { moment, lines } = lyrics;
  const track = lyrics.view.track!;
  const at = focusIndex(moment);
  const nextIndex = moment.index >= 0 ? moment.index + 1 : moment.next;
  const next =
    lyrics.mode === 'lines' && look.lines.bubble > 1 && nextIndex >= 0
      ? lines[nextIndex]
      : undefined;
  const main = focusText(lyrics);
  const footTitle = look.title && lyrics.mode === 'lines' ? track.title : '';
  const width = useFitWidth(
    measure,
    34,
    slot?.width ?? 320,
    `${main}|${next?.text ?? ''}|${footTitle}|${card.picture}`,
  );
  // The next line shows once the current one is well under way, so it never pulls the eye first.
  const current = moment.index >= 0 ? lines[moment.index] : undefined;
  const soon = current
    ? cssTiming(current.startMs + 0.6 * (current.endMs - current.startMs), 0, moment.t, moment.rate)
    : null;
  return (
    <div className={`ly-bubble-slot${slot?.below ? ' below' : ''}`} style={slotStyle(slot)}>
      <div ref={surface} className="ly-surface ly-bubble" style={{ width }}>
        <div
          key={lyrics.mode === 'lines' ? at : 'song'}
          className="ly-b-line ly-txt"
          aria-hidden="true"
          lang={lyrics.mode === 'lines' && at >= 0 ? langOf(lyrics, at) : undefined}
        >
          {lyrics.mode === 'song' && <NoteIcon className="sway" />}
          <Focus lyrics={lyrics} look={look} anchor={anchor} />
        </div>
        {next && (
          <div
            key={`${nextIndex}:${anchor}`}
            aria-hidden="true"
            className={`ly-b-next ly-txt${soon ? ' later' : ''}`}
            style={soon ? { animationDelay: `${soon.delayMs}ms` } : undefined}
            lang={langOf(lyrics, nextIndex)}
          >
            {next.text}
          </div>
        )}
        {(card.picture || footTitle) && (
          <div className="ly-b-foot">
            <Handle small cover={cover} card={card} />
            {footTitle && (
              <span className="ly-small ly-txt" aria-hidden="true">
                {footTitle}
              </span>
            )}
          </div>
        )}
        <span ref={measure} className="ly-measure" aria-hidden="true">
          <span className="ly-b-line">{main}</span>
          {next && <span className="ly-b-next">{next.text}</span>}
          {footTitle && (
            <span className={`ly-small${card.picture ? ' ly-b-foot-room' : ''}`}>{footTitle}</span>
          )}
        </span>
      </div>
    </div>
  );
}

function Columns({ lyrics, look, cover, card, surface, anchor, slot }: DesignProps) {
  const n = look.lines.columns;
  const track = lyrics.view.track!;
  const rows =
    lyrics.mode === 'lines' ? rowsAround(lyrics.lines, lyrics.moment, n, n >= 3 ? 1 : 0) : [];
  const glide = useRef<HTMLDivElement>(null);
  useGlide(glide, rows.map((r) => (r.kind === 'line' ? r.index : `b${r.before}`)).join());
  // Latin and other scripts would lie on their side down a column; they run across.
  const across = !readsDownwards(lyrics.lines, track.title);
  return (
    <div className={`ly-columns${slot?.below ? ' below' : ''}`} style={slotStyle(slot)}>
      <div ref={surface} className={`ly-surface ly-vpanel${across ? ' across' : ''}`}>
        {(card.picture || look.title) && (
          <div className="ly-vhead">
            <Handle small cover={cover} card={card} />
            {look.title && (
              <span className="ly-vtitle ly-txt" aria-hidden="true">
                {track.title}
              </span>
            )}
          </div>
        )}
        <div ref={glide} className="ly-vcols ly-txt" aria-hidden="true">
          {lyrics.mode === 'song' ? (
            <div className="ly-vcol current ly-song">
              <NoteIcon className="sway" />
            </div>
          ) : (
            rows.map((r) =>
              r.kind === 'break' ? (
                <div
                  key={`b${r.before}`}
                  data-k={`b${r.before}`}
                  className="ly-vcol current ly-brk"
                >
                  <BreakMark look={look} moment={lyrics.moment} />
                </div>
              ) : (
                <div
                  key={r.index}
                  data-k={r.index}
                  className={`ly-vcol ${r.state}`}
                  lang={langOf(lyrics, r.index)}
                >
                  {r.state === 'current' ? (
                    <Sung key={anchor} line={lyrics.lines[r.index]!} moment={lyrics.moment} />
                  ) : (
                    lineText(lyrics, r.index)
                  )}
                </div>
              ),
            )
          )}
        </div>
      </div>
    </div>
  );
}

const DESIGNS = {
  island: Island,
  captions: Captions,
  stack: Stack,
  bubble: Bubble,
  columns: Columns,
};

/**
 * The lyrics in the chosen design, on the screen (their own window) or beside her
 * (her window, in the slot she keeps for them). Screen readers skip the lines: a
 * new one every few seconds would drown out everything else. The picture that
 * opens the song's card is a real, named button.
 */
export function LyricsDisplay({
  lyrics,
  look,
  slot = null,
  cardStyle,
}: {
  lyrics: Lyrics;
  look: LyricsLook;
  slot?: HerSlot | null;
  /** Beside her, where the card goes in her window. */
  cardStyle?: CSSProperties;
}) {
  const surface = useRef<HTMLDivElement>(null);
  const card = useCard(lyrics, look);
  const track = lyrics.view.track;
  const cover = useCover(track?.cover ?? '', look.card.cover);
  const service = track ? linkServiceFor(look, track) : 'ytmusic';
  const details = useDetails(
    card.open,
    track?.key ?? '',
    look.card.year || (look.card.album && !track?.album) || (look.links && service === 'ytmusic'),
  );
  const showing =
    lyrics.mode !== null &&
    track !== null &&
    !(lyrics.mode === 'song' && look.breaks === 'none') &&
    (slot !== null || screenSpot(look) !== null);
  usePeek(surface, look.peek && showing, `${look.design}:${slot ? 'her' : 'screen'}`);
  if (!showing) return null;

  const alpha = lookAlpha(look);
  const Design = DESIGNS[look.design];
  const anchor = `${lyrics.view.anchorAt}:${lyrics.view.playback.seq}`;
  const cardNode = card.open ? (
    <SongCard lyrics={lyrics} look={look} cover={cover} details={details} card={card} />
  ) : null;
  const style = {
    '--ly-s': look.size / 100,
    '--ly-bg-a': alpha.background,
    '--ly-text-a': alpha.text,
  } as CSSProperties;
  const classes = [
    'ly',
    slot ? 'at-her' : 'at-screen',
    look.peek ? 'peek' : '',
    `theme-${look.theme}`,
    `hl-${look.highlight}`,
    alpha.background < 0.35 ? 'bare' : '',
    lyrics.moment.paused ? 'paused' : '',
  ]
    .filter(Boolean)
    .join(' ');
  return (
    <div className={classes} style={style}>
      <Design
        lyrics={lyrics}
        look={look}
        cover={cover}
        card={card}
        surface={surface}
        anchor={anchor}
        slot={slot}
        cardNode={slot ? null : cardNode}
      />
      {slot && cardNode && (
        <div className="ly-card-place" style={cardStyle}>
          {cardNode}
        </div>
      )}
    </div>
  );
}

// ---------- the slot beside her ----------

let canvas: HTMLCanvasElement | null = null;
function textWidth(text: string, font: string): number {
  canvas ??= document.createElement('canvas');
  const ctx = canvas.getContext('2d');
  if (!ctx) return text.length * 10;
  ctx.font = font;
  return ctx.measureText(text).width;
}

const UI_FONT =
  "'Segoe UI Variable Display', 'Segoe UI', 'Microsoft JhengHei UI', 'Yu Gothic UI', sans-serif";
const PIXEL_FONT = "'Cubic 11', 'PxPlus IBM VGA 8x16', 'Microsoft JhengHei UI', sans-serif";

/**
 * The room she keeps beside her for lyrics drawn there: as wide as the song's
 * longest line needs (up to `maxWidth`) and as tall as the design's lines. It
 * stays the same for the whole song, so nothing around her moves between lines;
 * the background inside fits each line (see useFitWidth).
 */
export function herSlotSize(
  look: LyricsLook,
  lines: readonly TimedLine[],
  title: string,
  maxWidth: number,
): { width: number; height: number } | null {
  if (maxWidth <= 0) return null;
  const s = look.size / 100;
  const family = look.theme === 'pixel' ? PIXEL_FONT : UI_FONT;
  const longest = (px: number, weight: number) =>
    Math.max(
      textWidth(title, `600 ${Math.round(12 * s)}px ${family}`),
      ...lines.map((l) => textWidth(l.text, `${weight} ${px}px ${family}`)),
      40,
    );
  const n = linesShown(look);
  switch (look.design) {
    case 'island': {
      const want = longest(15 * s, 650) + 28 * s + 44;
      const width = Math.min(maxWidth, Math.round(460 * s), Math.ceil(want));
      const rows = want > width ? 2 : 1;
      return { width, height: Math.ceil(rows * 15 * s * 1.4 + (look.title ? 16 * s : 0) + 20) };
    }
    case 'stack': {
      const width = Math.min(maxWidth, Math.ceil(longest(20 * s, 700) + 36));
      const height = 26 * s + (n + 1) * 20 * s * 1.35 + 24;
      return { width, height: Math.min(HER_MAX_HEIGHT, Math.ceil(height)) };
    }
    case 'bubble': {
      const want = longest(17 * s, 700) + 34;
      const width = Math.min(maxWidth, Math.round(340 * s), Math.ceil(want));
      const rows = want > width ? 2 : 1;
      const next = n > 1 ? 13 * s * 1.4 + 3 : 0;
      const height = rows * 17 * s * 1.4 + next + 24 * s + 22 + 10;
      return { width, height: Math.min(HER_MAX_HEIGHT, Math.ceil(height)) };
    }
    case 'columns': {
      if (!readsDownwards(lines, title)) {
        // Narrow columns of lines running across, under a row with the picture and title.
        const col = ACROSS_COLUMN_EM * 17 * s;
        const width = Math.min(maxWidth, Math.ceil(n * col + (n - 1) * 12 + 20 + 28));
        const rows = Math.ceil((longest(17 * s, 700) * 1.15) / col) + 1;
        const head = 20 * s + 15;
        return {
          width,
          height: Math.min(HER_MAX_COLUMNS, Math.ceil(rows * 17 * s * 1.3 + head + 28)),
        };
      }
      const col = 22 * s * 1.6;
      const width = Math.min(maxWidth, Math.ceil((n + 1) * col + 28));
      const height = Math.min(
        HER_MAX_COLUMNS,
        Math.ceil(longest(22 * s, 600) * 1.12 + 30 * s + 28),
      );
      return { width, height };
    }
    default:
      return null;
  }
}

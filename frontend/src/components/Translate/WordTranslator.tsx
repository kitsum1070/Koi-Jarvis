import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react';
import { Check, Copy, Languages, Volume2, X } from 'lucide-react';
import { useAppStore } from '../../lib/store';
import {
  hasLetters,
  isCode,
  isEditable,
  languageName,
  lookupWord,
  MAX_LOOKUP_CHARS,
  onTranslateRequest,
  rangeRect,
  selectedText,
  speak,
  TRANSLATE_LANGUAGES,
  translateText,
  voiceFor,
  wordAtPoint,
  type LookupResult,
  type PickedText,
  type TextResult,
} from '../../lib/translate';

type Result =
  | { kind: 'loading' }
  | { kind: 'word'; data: LookupResult }
  | { kind: 'text'; data: TextResult }
  | { kind: 'error'; message: string };

interface Opened {
  picked: PickedText;
  /** Opened with the T key: the card takes the keyboard and gives it back on close. */
  byKeyboard: boolean;
  returnFocus: HTMLElement | null;
}

type Rect = PickedText['rect'];

const GAP = 8;
const EDGE = 8;

const SURFACE: CSSProperties = {
  background: 'var(--color-surface)',
  color: 'var(--color-text)',
  border: '1px solid var(--color-border)',
  boxShadow: 'var(--shadow-lg)',
};

/** Where the card goes: under the words, or over them when there is no room below. */
function place(anchor: Rect, width: number, height: number): { left: number; top: number } {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const left = Math.max(EDGE, Math.min(anchor.left, vw - width - EDGE));
  const below = anchor.bottom + GAP;
  const above = anchor.top - GAP - height;
  const top = below + height <= vh - EDGE || above < EDGE ? Math.min(below, vh - height - EDGE) : above;
  return { left, top: Math.max(EDGE, top) };
}

function useVoices(): number {
  const [count, setCount] = useState(() =>
    typeof window !== 'undefined' && 'speechSynthesis' in window ? window.speechSynthesis.getVoices().length : 0,
  );
  useEffect(() => {
    if (!('speechSynthesis' in window)) return;
    const update = () => setCount(window.speechSynthesis.getVoices().length);
    window.speechSynthesis.addEventListener('voiceschanged', update);
    return () => window.speechSynthesis.removeEventListener('voiceschanged', update);
  }, []);
  return count;
}

function SpeakButton({ text, lang, label }: { text: string; lang: string; label: string }) {
  useVoices();
  if (!text || !voiceFor(lang)) return null;
  return (
    <button
      type="button"
      onClick={() => speak(text, lang)}
      className="translator-icon-button"
      aria-label={label}
      title={label}
    >
      <Volume2 size={14} aria-hidden="true" />
    </button>
  );
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="translator-text-button"
      onClick={() => {
        void navigator.clipboard?.writeText(text);
        setCopied(true);
        window.setTimeout(() => setCopied(false), 1500);
      }}
    >
      {copied ? <Check size={13} aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />}
      {copied ? 'Copied' : 'Copy'}
    </button>
  );
}

function WordDetails({ data }: { data: LookupResult }) {
  return (
    <>
      {data.meanings.length > 0 && (
        <dl className="translator-meanings">
          {data.meanings.map((m) => (
            <div key={m.pos} className="translator-meaning">
              <dt>{m.pos}</dt>
              <dd lang={data.target}>{m.terms.map((t) => t.word).join(' · ')}</dd>
            </div>
          ))}
        </dl>
      )}
      {data.definitions.length > 0 && (
        <div className="translator-definitions">
          {data.definitions.map((d) => (
            <div key={d.pos}>
              <div className="translator-pos">{d.pos}</div>
              <ol>
                {d.entries.map((e) => (
                  <li key={e.gloss}>
                    <span lang={data.source}>{e.gloss}</span>
                    {e.example && (
                      <span className="translator-example" lang={data.source}>
                        “{e.example}”
                      </span>
                    )}
                  </li>
                ))}
              </ol>
            </div>
          ))}
        </div>
      )}
    </>
  );
}

/**
 * Translates words anywhere in the app: double-click a word, select text and
 * press the Translate button, or press T over a word or a selection (button
 * and link labels included). The card shows the translation, how to say it,
 * dictionary meanings and English definitions.
 */
export function WordTranslator() {
  const target = useAppStore((s) => s.settings.translateLanguage);
  const [opened, setOpened] = useState<Opened | null>(null);
  const [result, setResult] = useState<Result>({ kind: 'loading' });
  const [chip, setChip] = useState<PickedText | null>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const [chipPos, setChipPos] = useState<{ left: number; top: number } | null>(null);
  const [, setTick] = useState(0);
  const card = useRef<HTMLDivElement>(null);
  const chipRef = useRef<HTMLButtonElement>(null);
  const pointer = useRef<{ x: number; y: number } | null>(null);
  const request = useRef(0);
  const openedRef = useRef<Opened | null>(null);
  openedRef.current = opened;

  const close = useCallback(() => {
    const now = openedRef.current;
    setOpened(null);
    setPos(null);
    if (now?.byKeyboard && now.returnFocus?.isConnected) now.returnFocus.focus();
  }, []);

  const open = useCallback((picked: PickedText, byKeyboard: boolean) => {
    setChip(null);
    setPos(null);
    const active = document.activeElement;
    const returnFocus =
      active instanceof HTMLElement && !card.current?.contains(active) ? active : openedRef.current?.returnFocus ?? null;
    setOpened({ picked, byKeyboard, returnFocus });
  }, []);

  // Looks the text up whenever it or the language changes.
  useEffect(() => {
    if (!opened) return;
    const id = ++request.current;
    const text = opened.picked.text;
    setResult({ kind: 'loading' });
    const job: Promise<Result> =
      text.length > MAX_LOOKUP_CHARS
        ? translateText(text, target).then((data) => ({ kind: 'text', data }))
        : lookupWord(text, target).then((data) => ({ kind: 'word', data }));
    job
      .catch((e: unknown) => ({ kind: 'error' as const, message: e instanceof Error ? e.message : String(e) }))
      .then((r) => {
        if (id === request.current) setResult(r);
      });
  }, [opened, target]);

  // Opened from the keyboard: the card takes focus so Tab and screen readers reach it.
  // Only once it is placed, as a hidden element cannot take focus.
  const placed = pos !== null;
  useEffect(() => {
    if (opened?.byKeyboard && placed && !card.current?.contains(document.activeElement)) {
      card.current?.focus({ preventScroll: true });
    }
  }, [opened, placed]);

  // Keeps the card beside its words as the page scrolls; closes once they leave the screen.
  useLayoutEffect(() => {
    if (!opened || !card.current) return;
    const anchor = (opened.picked.range && rangeRect(opened.picked.range)) || opened.picked.rect;
    if (anchor.bottom < 0 || anchor.top > window.innerHeight) {
      close();
      return;
    }
    const box = card.current.getBoundingClientRect();
    const next = place(anchor, box.width, box.height);
    if (!pos || Math.abs(pos.left - next.left) > 0.5 || Math.abs(pos.top - next.top) > 0.5) setPos(next);
  });

  useLayoutEffect(() => {
    if (!chip || !chipRef.current) {
      if (chipPos) setChipPos(null);
      return;
    }
    const box = chipRef.current.getBoundingClientRect();
    const r = (chip.range && rangeRect(chip.range)) || chip.rect;
    const next = {
      left: Math.max(EDGE, Math.min(r.right - box.width, window.innerWidth - box.width - EDGE)),
      top: r.bottom + 6 + box.height > window.innerHeight - EDGE ? r.top - 6 - box.height : r.bottom + 6,
    };
    if (!chipPos || chipPos.left !== next.left || chipPos.top !== next.top) setChipPos(next);
  });

  useEffect(() => {
    const inOurs = (node: EventTarget | null) =>
      node instanceof Node && (!!card.current?.contains(node) || !!chipRef.current?.contains(node));

    const onPointerMove = (e: PointerEvent) => {
      pointer.current = { x: e.clientX, y: e.clientY };
    };
    const onDoubleClick = (e: MouseEvent) => {
      if (!useAppStore.getState().settings.translateOnDoubleClick) return;
      const t = e.target as Node | null;
      if (chipRef.current?.contains(t) || isEditable(t) || isCode(t)) return;
      // Inside the card a double-click looks up that word instead.
      const picked = selectedText(null);
      if (picked && picked.text.length <= 80) open(picked, false);
    };
    const onMouseUp = (e: MouseEvent) => {
      if (e.button !== 0 || e.detail > 1 || inOurs(e.target)) return;
      if (!useAppStore.getState().settings.translateSelectionButton) return;
      // The selection is final once the click has finished.
      window.setTimeout(() => {
        const picked = selectedText(card.current);
        setChip(picked && picked.text.length > 1 ? picked : null);
      }, 0);
    };
    const onMouseDown = (e: MouseEvent) => {
      if (inOurs(e.target)) return;
      setChip(null);
      if (openedRef.current) close();
    };
    const onSelectionChange = () => {
      const sel = window.getSelection();
      if (!sel || sel.isCollapsed) setChip(null);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      if (openedRef.current) {
        e.preventDefault();
        e.stopPropagation();
        close();
      } else {
        setChip(null);
      }
    };
    const onMove = () => setTick((n) => n + 1);

    document.addEventListener('pointermove', onPointerMove, { passive: true });
    document.addEventListener('dblclick', onDoubleClick);
    document.addEventListener('mouseup', onMouseUp);
    document.addEventListener('mousedown', onMouseDown, true);
    document.addEventListener('selectionchange', onSelectionChange);
    window.addEventListener('keydown', onKeyDown, true);
    window.addEventListener('scroll', onMove, { capture: true, passive: true });
    window.addEventListener('resize', onMove);
    const offRequest = onTranslateRequest(() => {
      const fromPointer = pointer.current
        ? wordAtPoint(pointer.current.x, pointer.current.y, card.current)
        : null;
      const picked = selectedText(card.current) ?? fromPointer ?? labelAtPointer(pointer.current);
      if (!picked) return false;
      open(picked, true);
      return true;
    });
    return () => {
      document.removeEventListener('pointermove', onPointerMove);
      document.removeEventListener('dblclick', onDoubleClick);
      document.removeEventListener('mouseup', onMouseUp);
      document.removeEventListener('mousedown', onMouseDown, true);
      document.removeEventListener('selectionchange', onSelectionChange);
      window.removeEventListener('keydown', onKeyDown, true);
      window.removeEventListener('scroll', onMove, true);
      window.removeEventListener('resize', onMove);
      offRequest();
    };
  }, [open, close]);

  const setTarget = (code: string) => useAppStore.getState().updateSettings({ translateLanguage: code });

  const text = opened?.picked.text ?? '';
  const word = result.kind === 'word' ? result.data : null;
  const shownTarget = result.kind === 'word' || result.kind === 'text' ? result.data.target : target;
  const source = result.kind === 'word' || result.kind === 'text' ? result.data.source : '';
  const translation = result.kind === 'word' ? result.data.translation : result.kind === 'text' ? result.data.text : '';

  return (
    <>
      {chip && (
        <button
          ref={chipRef}
          type="button"
          className="translator-chip"
          style={{
            ...SURFACE,
            position: 'fixed',
            left: chipPos?.left ?? -9999,
            top: chipPos?.top ?? -9999,
          }}
          // Keeps the selection: a press on a button would clear it.
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => open(chip, false)}
        >
          <Languages size={13} aria-hidden="true" />
          Translate
        </button>
      )}
      {opened && (
        <div
          ref={card}
          role="dialog"
          aria-label={`Translation of ${text.length > 40 ? `${text.slice(0, 40)}...` : text}`}
          tabIndex={-1}
          className="translator-card"
          style={{
            ...SURFACE,
            position: 'fixed',
            left: pos?.left ?? -9999,
            top: pos?.top ?? -9999,
            visibility: pos ? 'visible' : 'hidden',
          }}
        >
          <div className="translator-head">
            <div className="min-w-0">
              <span className={`translator-original${text.length > 60 ? ' long' : ''}`} lang={source || undefined}>
                {text}
              </span>
              {word?.src_translit && <span className="translator-ipa">/{word.src_translit}/</span>}
            </div>
            <div className="flex items-center shrink-0">
              {source && text.length <= 300 && (
                <SpeakButton text={text} lang={source} label={`Say it in ${languageName(source)}`} />
              )}
              <button type="button" onClick={close} className="translator-icon-button" aria-label="Close translation">
                <X size={14} aria-hidden="true" />
              </button>
            </div>
          </div>

          <div aria-live="polite" className="translator-body">
            {result.kind === 'loading' && <p className="translator-muted">Translating...</p>}
            {result.kind === 'error' && (
              <p className="translator-error" role="alert">
                {result.message}
              </p>
            )}
            {translation && (
              <div className="translator-result">
                <div className="flex items-start gap-1">
                  <p className={`translator-translation${result.kind === 'text' ? ' long' : ''}`} lang={shownTarget}>
                    {translation}
                  </p>
                  {translation.length <= 300 && (
                    <SpeakButton
                      text={translation}
                      lang={shownTarget}
                      label={`Say it in ${languageName(shownTarget)}`}
                    />
                  )}
                </div>
                {word?.translit && word.translit !== word.translation && (
                  <p className="translator-muted">{word.translit}</p>
                )}
              </div>
            )}
            {word && <WordDetails data={word} />}
          </div>

          <div className="translator-foot">
            <label className="translator-lang">
              <span>
                {source ? `${languageName(source)} to` : 'To'}
              </span>
              <select value={target} onChange={(e) => setTarget(e.target.value)} aria-label="Translate to">
                {TRANSLATE_LANGUAGES.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.name}
                  </option>
                ))}
              </select>
            </label>
            {translation && <CopyButton text={translation} />}
          </div>
          {(result.kind === 'word' || result.kind === 'text') && result.data.switched && (
            <p className="translator-muted translator-note">
              Already in {languageName(target)}, so shown in {languageName(shownTarget)}.
            </p>
          )}
        </div>
      )}
    </>
  );
}

/** The name of an icon button or link under the pointer, such as "Copy message". */
function labelAtPointer(at: { x: number; y: number } | null): PickedText | null {
  if (!at) return null;
  const el = document.elementFromPoint(at.x, at.y)?.closest('button, a, [role="button"], [title]');
  if (!el || isEditable(el)) return null;
  const label = (el.getAttribute('aria-label') || el.getAttribute('title') || el.textContent || '').trim();
  if (!label || !hasLetters(label)) return null;
  const r = el.getBoundingClientRect();
  return { text: label, range: null, rect: { left: r.left, top: r.top, right: r.right, bottom: r.bottom } };
}

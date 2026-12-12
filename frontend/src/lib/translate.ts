import { apiFetch } from './api';

/**
 * Word lookup and reply translation through the server's /v1/translate
 * routes (Google Translate), plus the DOM helpers the translator uses to find
 * the text a person picked.
 */

export interface TranslateLanguage {
  code: string;
  name: string;
}

/** Languages offered for translation, in the order the pickers show them. */
export const TRANSLATE_LANGUAGES: readonly TranslateLanguage[] = [
  { code: 'zh-HK', name: 'Chinese (Hong Kong)' },
  { code: 'yue', name: 'Cantonese (spoken)' },
  { code: 'zh-TW', name: 'Chinese (Taiwan)' },
  { code: 'zh-CN', name: 'Chinese (Simplified)' },
  { code: 'en', name: 'English' },
  { code: 'ja', name: 'Japanese' },
  { code: 'ko', name: 'Korean' },
  { code: 'fr', name: 'French' },
  { code: 'de', name: 'German' },
  { code: 'es', name: 'Spanish' },
  { code: 'it', name: 'Italian' },
  { code: 'pt', name: 'Portuguese' },
  { code: 'ru', name: 'Russian' },
  { code: 'ar', name: 'Arabic' },
  { code: 'hi', name: 'Hindi' },
  { code: 'th', name: 'Thai' },
  { code: 'vi', name: 'Vietnamese' },
  { code: 'id', name: 'Indonesian' },
  { code: 'ms', name: 'Malay' },
  { code: 'tl', name: 'Filipino' },
];

export const DEFAULT_TRANSLATE_TARGET = 'zh-HK';

/** Name of a language code for people, e.g. "Chinese (Traditional)". */
export function languageName(code: string): string {
  const known = TRANSLATE_LANGUAGES.find((l) => l.code === code);
  if (known) return known.name;
  try {
    const names = new Intl.DisplayNames(['en-GB'], { type: 'language' });
    return names.of(code) ?? code;
  } catch {
    return code;
  }
}

export interface LookupMeaning {
  pos: string;
  terms: { word: string; back: string[] }[];
}

export interface LookupDefinition {
  pos: string;
  entries: { gloss: string; example: string }[];
}

export interface LookupResult {
  text: string;
  translation: string;
  source: string;
  target: string;
  switched: boolean;
  translit: string;
  src_translit: string;
  meanings: LookupMeaning[];
  definitions: LookupDefinition[];
  examples: string[];
}

export interface TextResult {
  text: string;
  source: string;
  target: string;
  switched: boolean;
}

/** Longest text the lookup route takes; longer picks are translated as text. */
export const MAX_LOOKUP_CHARS = 600;
export const MAX_TEXT_CHARS = 20_000;

const cache = new Map<string, Promise<unknown>>();
const CACHE_MAX = 200;

async function post<T>(path: string, body: Record<string, string>): Promise<T> {
  let res: Response;
  try {
    res = await apiFetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error('Cannot reach the Jarvis server.');
  }
  if (!res.ok) {
    let detail = '';
    try {
      const data = await res.json();
      if (typeof data?.detail === 'string') detail = data.detail;
    } catch {}
    if (res.status === 404) detail = 'Restart Jarvis to turn on translation.';
    throw new Error(detail || `Translation failed (${res.status}).`);
  }
  return (await res.json()) as T;
}

function cached<T>(key: string, load: () => Promise<T>): Promise<T> {
  const hit = cache.get(key) as Promise<T> | undefined;
  if (hit) return hit;
  const promise = load();
  cache.set(key, promise);
  promise.catch(() => cache.delete(key));
  if (cache.size > CACHE_MAX) cache.delete(cache.keys().next().value as string);
  return promise;
}

/** Looks up a word or a short phrase: translation, meanings and definitions. */
export function lookupWord(text: string, target: string): Promise<LookupResult> {
  const clean = text.trim();
  return cached(`lookup\u0000${target}\u0000${clean}`, () =>
    post<LookupResult>('/v1/translate/lookup', { text: clean, target }),
  );
}

/** Translates a whole reply written in Markdown, keeping code and links. */
export function translateText(text: string, target: string): Promise<TextResult> {
  return cached(`text\u0000${target}\u0000${text}`, () =>
    post<TextResult>('/v1/translate/text', { text: text.slice(0, MAX_TEXT_CHARS), target }),
  );
}

// ── Picking text on the page ────────────────────────────────────────────

/** Text a person picked, with where it is on screen. */
export interface PickedText {
  text: string;
  /** Kept so the translation can follow the words when the page scrolls. */
  range: Range | null;
  rect: { left: number; top: number; right: number; bottom: number };
}

/** True for form fields and editable regions, where typing comes first. */
export function isEditable(node: Node | null): boolean {
  const el = node instanceof Element ? node : node?.parentElement;
  if (!el) return false;
  return !!el.closest('input, textarea, select, [contenteditable]:not([contenteditable="false"]), [role="textbox"]');
}

/** Code and maths are not translated. */
export function isCode(node: Node | null): boolean {
  const el = node instanceof Element ? node : node?.parentElement;
  return !!el?.closest('pre, code, kbd, .katex');
}

export function hasLetters(text: string): boolean {
  return /\p{L}/u.test(text);
}

function rectOf(range: Range): PickedText['rect'] | null {
  const rects = Array.from(range.getClientRects()).filter((r) => r.width > 0 || r.height > 0);
  const box = rects.length ? rects[rects.length - 1] : range.getBoundingClientRect();
  if (!box || (box.width === 0 && box.height === 0)) return null;
  const all = rects.length ? rects : [box];
  return {
    left: Math.min(...all.map((r) => r.left)),
    top: Math.min(...all.map((r) => r.top)),
    right: Math.max(...all.map((r) => r.right)),
    bottom: Math.max(...all.map((r) => r.bottom)),
  };
}

/** Current position of a picked range, or null once its text is gone. */
export function rangeRect(range: Range): PickedText['rect'] | null {
  if (!range.startContainer.isConnected) return null;
  return rectOf(range);
}

/** The selected text, unless it is in a form field or inside `skip`. */
export function selectedText(skip?: Element | null): PickedText | null {
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || sel.rangeCount === 0) return null;
  const text = sel.toString().replace(/\s+/g, ' ').trim();
  if (!text || !hasLetters(text)) return null;
  const range = sel.getRangeAt(0);
  if (isEditable(range.commonAncestorContainer)) return null;
  if (skip && skip.contains(range.commonAncestorContainer)) return null;
  const rect = rectOf(range);
  if (!rect) return null;
  return { text, range: range.cloneRange(), rect };
}

interface WordSegment {
  segment: string;
  index: number;
  isWordLike?: boolean;
}

interface WordSegmenter {
  segment(text: string): Iterable<WordSegment>;
}

function wordSegmenter(): WordSegmenter | null {
  const Segmenter = (Intl as unknown as { Segmenter?: new (l: string, o: object) => WordSegmenter }).Segmenter;
  return Segmenter ? new Segmenter('en', { granularity: 'word' }) : null;
}

function caretAt(x: number, y: number): { node: Node; offset: number } | null {
  const doc = document as Document & {
    caretPositionFromPoint?: (x: number, y: number) => { offsetNode: Node; offset: number } | null;
    caretRangeFromPoint?: (x: number, y: number) => Range | null;
  };
  if (doc.caretPositionFromPoint) {
    const pos = doc.caretPositionFromPoint(x, y);
    return pos ? { node: pos.offsetNode, offset: pos.offset } : null;
  }
  const range = doc.caretRangeFromPoint?.(x, y);
  return range ? { node: range.startContainer, offset: range.startOffset } : null;
}

/** Bounds of the word around `offset` in `text`. */
export function wordBounds(text: string, offset: number): { start: number; end: number } | null {
  const segmenter = wordSegmenter();
  if (segmenter) {
    for (const s of segmenter.segment(text)) {
      const end = s.index + s.segment.length;
      if (offset >= s.index && offset < end) {
        return s.isWordLike === false || !hasLetters(s.segment) ? null : { start: s.index, end };
      }
    }
    return null;
  }
  const isWord = (ch: string) => /[\p{L}\p{M}'’-]/u.test(ch);
  if (!isWord(text[offset] ?? '')) return null;
  let start = offset;
  let end = offset;
  while (start > 0 && isWord(text[start - 1])) start--;
  while (end < text.length && isWord(text[end])) end++;
  return { start, end };
}

/**
 * The word under a screen point, for the keyboard shortcut. Works on button
 * and link labels too, which cannot be double-clicked without pressing them.
 */
export function wordAtPoint(x: number, y: number, skip?: Element | null): PickedText | null {
  const caret = caretAt(x, y);
  if (!caret || caret.node.nodeType !== Node.TEXT_NODE) return null;
  if (isEditable(caret.node) || isCode(caret.node)) return null;
  if (skip && skip.contains(caret.node)) return null;
  const text = caret.node.textContent ?? '';
  // The caret lands between characters; the pointer may be over the one before it.
  const bounds = wordBounds(text, caret.offset) ?? (caret.offset > 0 ? wordBounds(text, caret.offset - 1) : null);
  if (!bounds) return null;
  const range = document.createRange();
  range.setStart(caret.node, bounds.start);
  range.setEnd(caret.node, bounds.end);
  const rect = rectOf(range);
  if (!rect || x < rect.left - 2 || x > rect.right + 2 || y < rect.top - 2 || y > rect.bottom + 2) return null;
  return { text: text.slice(bounds.start, bounds.end), range, rect };
}

// ── Asking the translator from elsewhere ────────────────────────────────

type Listener = () => boolean;
let listener: Listener | null = null;

/** The translator registers here; the T shortcut calls `requestTranslate`. */
export function onTranslateRequest(fn: Listener): () => void {
  listener = fn;
  return () => {
    if (listener === fn) listener = null;
  };
}

/** Translates the selection or the word under the pointer; false if there is none. */
export function requestTranslate(): boolean {
  return listener ? listener() : false;
}

// ── Reading aloud ───────────────────────────────────────────────────────

/** Speech language for a translation language code. */
export function speechLang(code: string): string {
  if (code === 'en') return 'en-GB';
  if (code === 'yue') return 'zh-HK';
  return code;
}

/**
 * An installed voice for the language. Chinese needs the right region: a
 * Mandarin voice reading Hong Kong text is no help, so zh-HK and Cantonese
 * only use a Hong Kong voice.
 */
export function voiceFor(code: string): SpeechSynthesisVoice | null {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return null;
  const want = speechLang(code).toLowerCase();
  const base = want.split('-')[0];
  const voices = window.speechSynthesis.getVoices();
  const lang = (v: SpeechSynthesisVoice) => v.lang.toLowerCase().replace('_', '-');
  const exact = voices.find((v) => lang(v) === want);
  if (exact || base === 'zh') return exact ?? null;
  return voices.find((v) => lang(v).startsWith(`${base}-`) || lang(v) === base) ?? null;
}

/** Reads `text` aloud with a voice installed on this PC. */
export function speak(text: string, code: string): boolean {
  const voice = voiceFor(code);
  if (!voice) return false;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.voice = voice;
  u.lang = voice.lang;
  u.rate = 0.9;
  window.speechSynthesis.speak(u);
  return true;
}

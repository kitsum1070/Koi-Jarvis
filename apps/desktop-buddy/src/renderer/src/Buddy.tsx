import {
  forwardRef,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent,
  type PointerEvent,
} from 'react';
import { daypart, type Daypart } from '@shared/daypart';
import { cjkPixelSize } from '@shared/lyrics';
import {
  buddyLayout,
  GAP,
  INPUT_HEIGHT,
  lookupCardTop,
  PAD,
  type BuddyLayout,
} from '@shared/layout';
import { placedOnScreen } from '@shared/lyricsLook';
import type { Point } from '@shared/placement';
import { SNOOZE_CHOICES } from '@shared/snooze';
import { wordToLookUp, type LookupResult } from '@shared/translate';
import {
  DEFAULT_SPRITE_SCALE,
  type BuddyMood,
  type ReplyEvent,
  type WaitingReminder,
} from '@shared/types';
import crying from '../../../assets/koi/koi_crying.png';
import depressed from '../../../assets/koi/koi_depressed.png';
import heart from '../../../assets/koi/koi_heart.png';
import smile from '../../../assets/koi/koi_smile.png';
import star from '../../../assets/koi/koi_star.png';
import starHeart from '../../../assets/koi/koi_star_heart.png';
import typing from '../../../assets/koi/koi_typing.png';
import { useLyrics, useLyricsLook } from './Lyrics';
import { herSlotSize, LyricsDisplay } from './LyricsDisplay';
import {
  afterFailedSend,
  afterStop,
  focusAfterSettings,
  heldAnnouncement,
  messageToSend,
  putBack,
  shouldReclaimFocus,
  WORKING_TEXT,
} from './messageBox';
import {
  NO_REMINDERS,
  nextReminder,
  receiveReminders,
  reminderReply,
  shownReminder,
  showRemindersLabel,
  withoutReminder,
} from './reminderList';

const SPRITE: Record<BuddyMood, string> = {
  idle: smile,
  thinking: typing,
  working: star,
  happy: starHeart,
  love: heart,
  sad: crying,
};

/** Her resting face follows the clock: bright in the morning, sleepy late at night. */
const IDLE_SPRITE: Record<Daypart, string> = {
  morning: star,
  day: smile,
  evening: heart,
  night: depressed,
};

/** Face she pulls while the pointer rests on her, chosen to differ clearly from her resting face. */
const HOVER_SPRITE: Record<Daypart, string> = {
  morning: starHeart,
  day: star,
  evening: star,
  night: smile,
};

const SETTLE_MS = 4000;
const BUBBLE_MS = 12000;
/** The song's card beside her needs about this much room to open towards. */
const CARD_ROOM = 170;
const CARD_WIDTH = 300;

/**
 * Where the song's card opens in her window: past the lyrics beside her, away from her
 * face, so the lyrics and their picture stay in view. With no room there it opens over
 * the lyrics instead.
 */
function herCardStyle(
  slot: NonNullable<BuddyLayout['caption']>,
  view: { width: number; height: number },
): CSSProperties {
  const width = Math.min(CARD_WIDTH, view.width - 2 * PAD.side);
  const left = Math.round(
    Math.max(
      PAD.side,
      Math.min(slot.left + slot.width / 2 - width / 2, view.width - PAD.side - width),
    ),
  );
  const slotBottom = slot.top + slot.height;
  if (slot.below) {
    const past = view.height - PAD.bottom - (slotBottom + GAP);
    return past >= CARD_ROOM
      ? { left, top: slotBottom + GAP, width, maxHeight: past }
      : { left, top: slot.top, width, maxHeight: view.height - PAD.bottom - slot.top };
  }
  const past = slot.top - GAP - PAD.top;
  return past >= CARD_ROOM
    ? { left, bottom: view.height - (slot.top - GAP), width, maxHeight: past }
    : { left, bottom: view.height - slotBottom, width, maxHeight: slotBottom - PAD.top };
}
/** Long replies stay up for their reading time, about 15 characters a second. */
const READ_MS_PER_CHAR = 65;
/** While the pointer rests on the bubble it stays, checked again this often. */
const HOLD_RECHECK_MS = 3000;
/** "Copied" stays this long. */
const COPIED_MS = 2000;
const CLOCK_MS = 60_000;
/** Pointer travel in CSS pixels before a press on the face counts as a drag. */
const DRAG_THRESHOLD = 4;
/** Ctrl+scroll: wheel travel per size step (one notch of a mouse wheel is 100). */
const WHEEL_STEP = 50;
/** A long message wraps onto up to this many lines in the box, then scrolls. */
const MAX_INPUT_LINES = 6;

let measureCanvas: HTMLCanvasElement | null = null;
/** How wide `text` is in the font `el` uses, for deciding when the box needs more room. */
function textWidth(text: string, el: HTMLElement): number {
  measureCanvas ??= document.createElement('canvas');
  const ctx = measureCanvas.getContext('2d');
  if (!ctx) return 0;
  ctx.font = getComputedStyle(el).font;
  return ctx.measureText(text).width;
}

/** A word double-clicked in her bubble, being looked up or looked up. */
type Lookup =
  | { text: string; kind: 'loading' }
  | { text: string; kind: 'done'; data: LookupResult }
  | { text: string; kind: 'error'; message: string };

/** Her whole reply in the translation language, shown in place of the original. */
type ReplyTranslation =
  | { kind: 'loading' }
  | { kind: 'done'; text: string; target: string }
  | { kind: 'error'; message: string };

/** IPC errors arrive as "Error invoking remote method 'x': Error: message". */
function ipcMessage(e: unknown): string {
  const text = e instanceof Error ? e.message : String(e);
  return text.replace(/^Error invoking remote method '[^']+': (?:\w*Error: )?/, '');
}

/** The pointer rests on the bubble, or one of its controls was reached with the keyboard. */
function bubbleInUse(el: HTMLElement | null): boolean {
  if (!el) return false;
  return (
    el.matches(':hover') || (document.hasFocus() && el.querySelector(':focus-visible') !== null)
  );
}

/** A held Enter must not run through reminders nobody has read. */
function ignoreHeldEnter(e: ReactKeyboardEvent<HTMLButtonElement>): void {
  if (e.repeat && e.key === 'Enter') e.preventDefault();
}

interface BuddyProps {
  /** Her face's drawn size in CSS pixels. */
  face: number;
  /** Screen pixels per CSS pixel. */
  dpr: number;
  /** Opens settings, or closes them when open. */
  onOpenSettings: () => void;
  /** The settings window is open. */
  settingsOpen: boolean;
  /** Settings were closed with Esc, Done or the gear, so the keyboard comes back to her. */
  settingsRefocus: boolean;
}

export function Buddy({
  face: faceSize,
  dpr,
  onOpenSettings,
  settingsOpen,
  settingsRefocus,
}: BuddyProps) {
  const [mood, setMood] = useState<BuddyMood>('idle');
  /** Her last reply or notice. */
  const [finished, setReply] = useState<ReplyEvent | null>(null);
  /** The next reply so far. Jarvis can take it back, so there is nothing to do with it yet. */
  const [written, setWritten] = useState('');
  const writing = finished === null && written.trim() !== '';
  /** It covers the reminders until it fades or is closed. */
  const reply = useMemo<ReplyEvent | null>(
    () => (writing ? { text: written, notice: true } : finished),
    [writing, written, finished],
  );
  const [reminders, setReminders] = useState(NO_REMINDERS);
  const due = shownReminder(reminders);
  const dueNow = useMemo(() => due && reminderReply(due.reminder), [due?.reminder.id]);
  /** What the bubble says: a reply first, else a reminder. */
  const said = reply ?? dueNow;
  /** A message that failed after something else was typed in the box; see afterFailedSend. */
  const [unsent, setUnsent] = useState<string | null>(null);
  /** How the last press on Copy went; it goes back to Copy by itself. */
  const [copied, setCopied] = useState<'done' | 'failed' | null>(null);
  const [text, setText] = useState('');
  /** What the box holds now, for when a message fails long after it was sent. */
  const draft = useRef(text);
  draft.current = text;
  /** The next text put in the box is a stopped message, to be selected once it is there. */
  const selectRestored = useRef(false);
  useEffect(() => {
    if (selectRestored.current) inputRef.current?.select();
    selectRestored.current = false;
  }, [text]);
  const [busy, setBusy] = useState(false);
  /** A reply is on its way, so there is something to stop (unlike while Jarvis starts). */
  const [replying, setReplying] = useState(false);
  /** Set at once on send, so a quick second Enter cannot start another request. */
  const working = useRef(false);
  /** Read out by screen readers: that she is working, or that a message has to wait. */
  const [spoken, setSpoken] = useState('');
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const gear = useRef<HTMLButtonElement>(null);
  const openedFromGear = useRef(false);
  const wasSettingsOpen = useRef(settingsOpen);
  const form = useRef<HTMLFormElement>(null);
  const [inputHeight, setInputHeight] = useState(INPUT_HEIGHT);
  const [inputWide, setInputWide] = useState(false);
  const settle = useRef<number | undefined>(undefined);
  const fade = useRef<number | undefined>(undefined);
  const [part, setPart] = useState<Daypart>(() => daypart(new Date()));
  const press = useRef<{ x: number; y: number; dragging: boolean } | null>(null);
  const [hovered, setHovered] = useState(false);
  const spriteRow = useRef<HTMLDivElement>(null);
  const bubble = useRef<HTMLDivElement>(null);
  const bubbleText = useRef<HTMLSpanElement>(null);
  const dismiss = useRef<HTMLButtonElement>(null);
  const root = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<{ width: number; height: number } | null>(null);
  const [feet, setFeet] = useState<Point | null>(null);
  const [bubbleWidth, setBubbleWidth] = useState(0);
  const [bubbleHeight, setBubbleHeight] = useState(0);
  const [lookup, setLookup] = useState<Lookup | null>(null);
  const [translated, setTranslated] = useState<ReplyTranslation | null>(null);
  const lookupSeq = useRef(0);
  const [snoozeError, setSnoozeError] = useState('');
  const snoozing = useRef(false);
  const reminderInUse = useRef<() => boolean>(() => false);
  const wordRange = useRef<Range | null>(null);
  const card = useRef<HTMLDivElement>(null);
  const [cardAt, setCardAt] = useState<{ left: number; top: number; width: number } | null>(null);
  const heldHeight = useRef(0);
  const [, setScrolled] = useState(0);
  const lyrics = useLyrics();
  const look = useLyricsLook();
  // Lyrics drawn beside her get a slot of their own, sized for the whole song.
  const besideHer =
    lyrics.mode !== null &&
    !placedOnScreen(look) &&
    !(lyrics.mode === 'song' && look.breaks === 'none');
  const songTitle = lyrics.view.track?.title ?? '';
  const viewWidth = view?.width ?? 0;
  const lyricsSlot = useMemo(
    () =>
      besideHer && viewWidth > 0
        ? herSlotSize(look, lyrics.lines, songTitle, viewWidth - 2 * PAD.side)
        : null,
    [besideHer, look, lyrics.lines, songTitle, viewWidth],
  );
  // The Chinese pixel font's crisp size on this screen (see cjkPixelSize).
  const chinese = cjkPixelSize(dpr);

  // Where the main process put her feet; it moves them when she reaches an edge.
  useEffect(() => {
    const off = window.buddy.onPlacement(setFeet);
    void window.buddy.getPlacement().then((p) => setFeet((now) => now ?? p));
    return off;
  }, []);

  useLayoutEffect(() => {
    const el = root.current;
    if (!el) return;
    const measure = () =>
      setView((now) =>
        now && now.width === el.clientWidth && now.height === el.clientHeight
          ? now
          : { width: el.clientWidth, height: el.clientHeight },
      );
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  // The bubble is as wide as its text up to a limit, whatever its position, so
  // measuring it before it is placed cannot feed back into its width. Its height
  // tells the box how far to move out of its way; its limit does not depend on it.
  const measureBubble = () => {
    if (!bubble.current) return;
    setBubbleWidth(bubble.current.offsetWidth);
    setBubbleHeight(bubble.current.offsetHeight);
  };
  useLayoutEffect(measureBubble);
  useEffect(() => {
    const el = bubble.current;
    if (!el) return;
    const observer = new ResizeObserver(measureBubble);
    observer.observe(el, { box: 'border-box' });
    return () => observer.disconnect();
  }, []);

  // The tray or the global shortcut brought her back: be ready to type at once.
  useEffect(() => window.buddy.onFocusInput(() => inputRef.current?.focus()), []);

  // Closing settings with Escape, Done, the close button or the gear gives the
  // keyboard back to her: to the gear when settings were opened from it,
  // otherwise to the message box. A click in another window also closes them;
  // the keyboard is then elsewhere and stays there.
  useEffect(() => {
    if (settingsOpen) {
      openedFromGear.current = document.activeElement === gear.current;
    } else if (wasSettingsOpen.current) {
      const target = focusAfterSettings({
        openedFromGear: openedFromGear.current,
        windowFocused: settingsRefocus,
        active: document.activeElement,
        body: document.body,
      });
      if (target) (target === 'gear' ? gear.current : inputRef.current)?.focus();
    }
    wasSettingsOpen.current = settingsOpen;
  }, [settingsOpen]);

  // Ctrl+scroll on her face resizes her. Listening directly, because React's wheel
  // listener is passive and could not stop the page from scrolling.
  useEffect(() => {
    const row = spriteRow.current;
    if (!row) return;
    let travel = 0;
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey) return;
      e.preventDefault();
      travel += e.deltaY;
      if (Math.abs(travel) < WHEEL_STEP) return;
      window.buddy.nudgeSize(travel < 0 ? 1 : -1);
      travel = 0;
    };
    row.addEventListener('wheel', onWheel, { passive: false });
    return () => row.removeEventListener('wheel', onWheel);
  }, []);

  // Ctrl+= and Ctrl+- resize her while she has the keyboard, Ctrl+0 resets her size.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!e.ctrlKey || e.altKey || e.metaKey) return;
      if (e.key === '=' || e.key === '+') window.buddy.nudgeSize(1);
      else if (e.key === '-' || e.key === '_') window.buddy.nudgeSize(-1);
      else if (e.key === '0')
        void window.buddy.updateSettings({ spriteScale: DEFAULT_SPRITE_SCALE });
      else return;
      e.preventDefault();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => window.buddy.onMood(setMood), []);
  // Words that arrive once a reply is over (stopped, or in full) are not shown any more.
  useEffect(
    () => window.buddy.onReplyText((soFar) => setWritten(working.current ? soFar : '')),
    [],
  );
  useEffect(() => {
    const off = window.buddy.onNotice(setReply);
    window.buddy.ready();
    return off;
  }, []);

  // Reminders that came due before this page was ready (or before it was reloaded) are asked for.
  useEffect(() => {
    const receive = (waiting: WaitingReminder[]) =>
      setReminders((now) => receiveReminders(now, waiting, reminderInUse.current()));
    const off = window.buddy.reminders.onChange(receive);
    void window.buddy.reminders.get().then(receive);
    return off;
  }, []);

  useEffect(() => {
    const tick = window.setInterval(() => setPart(daypart(new Date())), CLOCK_MS);
    return () => window.clearInterval(tick);
  }, []);

  // Happy and sad faces relax back to idle; thinking and working stay until told otherwise.
  useEffect(() => {
    window.clearTimeout(settle.current);
    if (mood === 'happy' || mood === 'sad' || mood === 'love') {
      settle.current = window.setTimeout(() => setMood('idle'), SETTLE_MS);
    }
    return () => window.clearTimeout(settle.current);
  }, [mood]);

  // A new reply or reminder starts at its top, in its own words, with no word looked up. One
  // that is still being written stays where it was scrolled to, also when it is complete.
  const writtenBefore = useRef('');
  useEffect(() => {
    const before = writtenBefore.current;
    writtenBefore.current = writing ? written.trimEnd() : '';
    if (before && said?.text.startsWith(before)) return;
    if (bubbleText.current) bubbleText.current.scrollTop = 0;
    lookupSeq.current += 1;
    setLookup(null);
    setTranslated(null);
    setCopied(null);
    setSnoozeError('');
  }, [said]);

  useEffect(() => {
    if (copied !== 'done') return;
    const timer = window.setTimeout(() => setCopied(null), COPIED_MS);
    return () => window.clearTimeout(timer);
  }, [copied]);

  // While a translation is open, or a failed message waits to be put back, the bubble stays
  // until it is closed or replaced.
  const opened = lookup !== null || translated !== null;
  const pinned = opened || unsent !== null;
  reminderInUse.current = () => !reply && (opened || bubbleInUse(bubble.current));
  // A notice that stays up still makes way for a reminder, once it has been there to read,
  // except that Jarvis is being started: she can do nothing else meanwhile.
  const starting = busy && !replying;
  const fades = finished !== null && !pinned && (!finished.sticky || (due !== null && !starting));
  useEffect(() => {
    if (!finished || !fades) return;
    const hide = () => {
      if (bubbleInUse(bubble.current)) {
        fade.current = window.setTimeout(hide, HOLD_RECHECK_MS);
      } else {
        setReply(null);
      }
    };
    fade.current = window.setTimeout(
      hide,
      Math.max(BUBBLE_MS, (finished.text + (finished.note ?? '')).length * READ_MS_PER_CHAR),
    );
    return () => window.clearTimeout(fade.current);
  }, [finished, fades]);

  // Double-clicking a word in the bubble selects it; look that word up.
  const lookUpSelection = () => {
    const selection = window.getSelection();
    const text = wordToLookUp(selection?.toString() ?? '');
    if (!text) return;
    const range = selection && selection.rangeCount ? selection.getRangeAt(0).cloneRange() : null;
    wordRange.current = range;
    const id = ++lookupSeq.current;
    setLookup({ text, kind: 'loading' });
    window.buddy.translate.lookup(text).then(
      (data) => {
        if (id === lookupSeq.current) setLookup({ text, kind: 'done', data });
      },
      (e: unknown) => {
        if (id === lookupSeq.current) setLookup({ text, kind: 'error', message: ipcMessage(e) });
      },
    );
  };

  // The word's card floats over the bubble, above the word, so the reply stays where it is.
  useLayoutEffect(() => {
    const el = card.current;
    const base = root.current?.getBoundingClientRect();
    const box = bubble.current?.getBoundingClientRect();
    if (!lookup || !el || !base || !box) {
      if (cardAt) setCardAt(null);
      return;
    }
    const word = wordRange.current?.getBoundingClientRect();
    const span = word && word.height > 0 ? word : box;
    const next = {
      left: Math.round(box.left - base.left),
      width: Math.round(box.width),
      top: lookupCardTop(
        { top: span.top - base.top, bottom: span.bottom - base.top },
        el.offsetHeight,
        base.height,
      ),
    };
    if (
      !cardAt ||
      cardAt.left !== next.left ||
      cardAt.top !== next.top ||
      cardAt.width !== next.width
    ) {
      setCardAt(next);
    }
  });

  useEffect(() => {
    if (!lookup) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      e.preventDefault();
      setLookup(null);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [lookup]);

  const toggleTranslation = () => {
    if (translated && translated.kind !== 'error') {
      setTranslated(null);
      return;
    }
    if (!said) return;
    // The bubble keeps its size while the translation shows, so the text starts where it did.
    heldHeight.current = bubble.current?.offsetHeight ?? 0;
    const id = lookupSeq.current;
    setTranslated({ kind: 'loading' });
    window.buddy.translate.text(said.text).then(
      (r) => {
        if (id === lookupSeq.current)
          setTranslated((now) => now && { kind: 'done', text: r.text, target: r.target });
      },
      (e: unknown) => {
        if (id === lookupSeq.current)
          setTranslated((now) => now && { kind: 'error', message: ipcMessage(e) });
      },
    );
  };

  // The box stays editable while she works, so it never loses the keyboard on
  // its own. This only catches a focus that went nowhere, such as from the
  // Start Jarvis button, without taking it from where the user moved it.
  const reclaimFocus = () => {
    if (shouldReclaimFocus(document.activeElement, document.body, bubble.current)) {
      inputRef.current?.focus();
    }
  };

  const startJarvis = async () => {
    if (working.current) return;
    working.current = true;
    setBusy(true);
    setReply({ text: 'Starting Jarvis. This can take a minute...', sticky: true, notice: true });
    try {
      setReply(
        await window.buddy.jarvis
          .start()
          .catch((e: unknown): ReplyEvent => ({ text: ipcMessage(e), error: true })),
      );
    } finally {
      working.current = false;
      setBusy(false);
      setSpoken('');
      reclaimFocus();
    }
  };

  // While a reply is on its way, Enter keeps the draft in the box: one message at a time.
  const submit = async () => {
    const message = messageToSend(text, working.current);
    if (message === null) {
      // Said once: the same words again are not read out a second time.
      const held = heldAnnouncement(text, working.current);
      if (held) setSpoken(held);
      return;
    }
    working.current = true;
    setText('');
    setBusy(true);
    setReplying(true);
    setReply(null);
    setWritten('');
    setSpoken(WORKING_TEXT);
    try {
      const answer = await window.buddy
        .send(message)
        .catch((e: unknown): ReplyEvent => ({ text: ipcMessage(e), error: true }));
      if (answer.stopped) {
        const after = afterStop({
          message,
          draft: draft.current,
          mayHaveActed: answer.mayHaveActed ?? false,
          partly: !answer.notice,
        });
        setText(after.text);
        setReply({ ...answer, note: after.note });
        // Selected, so typing something else replaces it.
        selectRestored.current = after.restored;
      } else if (answer.error) {
        const failed = afterFailedSend({
          message,
          draft: draft.current,
          unsent,
          mayHaveActed: answer.mayHaveActed ?? false,
        });
        setText(failed.text);
        setUnsent(failed.unsent);
        setReply({ ...answer, note: failed.note });
      } else {
        setReply(answer);
      }
    } finally {
      working.current = false;
      setBusy(false);
      setReplying(false);
      setWritten('');
      // The reply is read out from the bubble.
      setSpoken('');
      reclaimFocus();
    }
  };

  const stopReply = () => {
    window.buddy.stop();
    // The Stop button is about to go, and must not take the keyboard with it.
    if (form.current?.contains(document.activeElement)) inputRef.current?.focus();
  };

  // Escape stops a reply wherever the keyboard is in her window. With a word's card open it
  // closes that instead, and while an IME is composing it belongs to the IME.
  useEffect(() => {
    if (!replying || lookup) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.isComposing || e.defaultPrevented) return;
      e.preventDefault();
      stopReply();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [replying, lookup]);

  // A bubble button that goes away when pressed must not take the keyboard with it. Pressed
  // with a key, it hands it to the next reminder's Dismiss, or else to the message box. After
  // a mouse click nothing moves, so the box does not open over what is behind her.
  const passKeyboardOn = ({ detail }: { detail: number }) => {
    if (detail !== 0) return;
    requestAnimationFrame(() => (dismiss.current ?? inputRef.current)?.focus());
  };

  const showNextReminder = () => setReminders(nextReminder);

  const dismissReminder = (e: MouseEvent) => {
    // The second half of a double-click would dismiss the next reminder unread.
    if (!due || e.detail > 1) return;
    const { id } = due.reminder;
    setReminders((now) => withoutReminder(now, id));
    window.buddy.reminders.dismiss(id);
    passKeyboardOn(e);
  };

  const snoozeReminder = async ({ detail }: { detail: number }, choice: string) => {
    if (!due || detail > 1 || snoozing.current) return;
    const { id } = due.reminder;
    const last = reminders.waiting.length === 1;
    snoozing.current = true;
    setSnoozeError('');
    setSpoken('');
    try {
      const done = await window.buddy.reminders.snooze(id, choice);
      // Jarvis may take a moment, so only if the user has not moved on to the box meanwhile.
      const stillHere = shouldReclaimFocus(document.activeElement, document.body, bubble.current);
      setReminders((now) => withoutReminder(now, id));
      // With more waiting the next one shows at once, as after Dismiss.
      if (last) setReply((now) => now ?? { text: done, notice: true });
      else setSpoken(done);
      if (stillHere) passKeyboardOn({ detail });
    } catch (e) {
      setSnoozeError(ipcMessage(e));
    } finally {
      snoozing.current = false;
    }
  };

  const showReminders = (e: MouseEvent) => {
    setReply(null);
    passKeyboardOn(e);
  };

  const putMessageBack = () => {
    if (unsent === null) return;
    setText((now) => putBack(unsent, now));
    setUnsent(null);
    inputRef.current?.focus();
  };

  const shownText = translated?.kind === 'done' ? translated.text : said?.text;
  const copyText = async () => {
    try {
      await navigator.clipboard.writeText(shownText ?? '');
      setCopied('done');
    } catch {
      setCopied('failed');
    }
  };

  // Dragging the face moves the window; a plain click focuses the message box.
  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || e.target !== e.currentTarget) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    press.current = { x: e.clientX, y: e.clientY, dragging: false };
    window.buddy.dragWindow('start');
  };

  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    const p = press.current;
    if (!p) return;
    if (!p.dragging && Math.hypot(e.clientX - p.x, e.clientY - p.y) < DRAG_THRESHOLD) return;
    p.dragging = true;
    window.buddy.dragWindow('move');
  };

  const onPointerUp = () => {
    const p = press.current;
    press.current = null;
    window.buddy.dragWindow('end');
    if (p && !p.dragging) inputRef.current?.focus();
  };

  const face = mood !== 'idle' ? SPRITE[mood] : (hovered ? HOVER_SPRITE : IDLE_SPRITE)[part];

  const layoutInput = {
    view: view ?? { width: 0, height: 0 },
    feet,
    face: faceSize,
    bubbleWidth,
    bubbleHeight: said ? bubbleHeight : 0,
    dpr,
    caption: lyricsSlot,
  };
  const at = buddyLayout({ ...layoutInput, inputHeight, inputWide });
  const narrowWidth = buddyLayout(layoutInput).input.width;

  // A message longer than the box wraps instead of scrolling sideways out of sight:
  // the box takes the column's full width, then grows a line at a time. Whether it
  // is wide depends only on the text, so the two measurements cannot feed each other.
  useLayoutEffect(() => {
    const el = inputRef.current;
    const box = form.current;
    if (!el || !box) return;
    const style = getComputedStyle(el);
    const padX = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
    const frameX = box.offsetWidth - el.clientWidth;
    const narrowText = narrowWidth - frameX - padX;
    const wide =
      text.includes('\n') || text.split('\n').some((line) => textWidth(line, el) > narrowText);
    if (wide !== inputWide) {
      setInputWide(wide);
      return;
    }
    const frameY = box.offsetHeight - el.offsetHeight;
    const lineHeight = parseFloat(style.lineHeight) || 16;
    const padY = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
    // Measured at no height without a scrollbar, which would narrow the text and wrap it.
    const saved = { height: el.style.height, overflow: el.style.overflowY };
    el.style.height = '0px';
    el.style.overflowY = 'hidden';
    const content = Math.min(el.scrollHeight, MAX_INPUT_LINES * lineHeight + padY);
    el.style.height = saved.height;
    el.style.overflowY = saved.overflow;
    const next = Math.max(INPUT_HEIGHT, Math.ceil(content + frameY));
    if (next !== inputHeight) setInputHeight(next);
  });
  const { side, grow } = at.bubble;
  const bubbleStyle = {
    left: at.bubble.left,
    right: at.bubble.right,
    top: at.bubble.top,
    bottom: at.bubble.bottom,
    maxWidth: at.bubble.maxWidth,
    maxHeight: at.bubble.maxHeight,
    minHeight:
      translated && heldHeight.current
        ? Math.min(heldHeight.current, at.bubble.maxHeight)
        : undefined,
    '--tail-at': `${at.bubble.tail}px`,
  } as CSSProperties;

  return (
    // Hidden until her feet are known, so she never shows in the wrong spot first.
    <div
      ref={root}
      className="buddy"
      style={
        {
          visibility: view && feet ? undefined : 'hidden',
          '--cjk-px': `${chinese.px}px`,
          '--cjk-row': `${chinese.row}px`,
        } as React.CSSProperties
      }
    >
      <div
        ref={bubble}
        className={`bubble ${side} grow-${grow} ${said ? 'show' : ''} ${said?.error ? 'error' : ''}`}
        style={bubbleStyle}
        role="status"
        // Read out once it is complete, instead of again with every word.
        aria-live={writing ? 'off' : undefined}
      >
        <span
          ref={bubbleText}
          className="bubble-text"
          onDoubleClick={writing ? undefined : lookUpSelection}
          onScroll={() => lookup && setScrolled((n) => n + 1)}
          lang={translated?.kind === 'done' ? translated.target : undefined}
          title={
            said && !said.action && !writing ? 'Double-click a word to translate it' : undefined
          }
        >
          {shownText}
        </span>
        {said?.note && <span className="bubble-note">{said.note}</span>}
        {/* The one in the message box moves up as the bubble grows; this one stays put. */}
        {writing && (
          <button type="button" className="bubble-link" onClick={stopReply}>
            Stop
          </button>
        )}
        {translated?.kind === 'error' && (
          <span className="bubble-note error">{translated.message}</span>
        )}
        {snoozeError && <span className="bubble-note error">{snoozeError}</span>}
        {copied === 'failed' && (
          <span className="bubble-note error">Could not copy. Select the text and use Ctrl+C.</span>
        )}
        {said && !said.error && !said.action && !said.notice && said.text.trim() && (
          <div className="bubble-row">
            <button
              type="button"
              className="bubble-link bubble-copy"
              onClick={() => void copyText()}
            >
              {copied === 'done' ? 'Copied' : 'Copy'}
            </button>
            <button
              type="button"
              className="bubble-link"
              onClick={toggleTranslation}
              disabled={translated?.kind === 'loading'}
            >
              {translated?.kind === 'loading'
                ? 'Translating...'
                : translated?.kind === 'done'
                  ? 'Show original'
                  : 'Translate'}
            </button>
          </div>
        )}
        {reply?.action === 'start-jarvis' && (
          <button
            type="button"
            className="bubble-action"
            onClick={() => void startJarvis()}
            disabled={busy}
          >
            Start Jarvis
          </button>
        )}
        {reply && unsent !== null && (
          <button type="button" className="bubble-link" title={unsent} onClick={putMessageBack}>
            Put my message back
          </button>
        )}
        {finished && due && (
          <button type="button" className="bubble-link" onClick={showReminders}>
            {showRemindersLabel(reminders.waiting.length)}
          </button>
        )}
        {!reply && due?.reminder.canSnooze && (
          <div className="bubble-row" role="group" aria-label="Snooze">
            <span className="bubble-note" aria-hidden="true">
              Snooze
            </span>
            {SNOOZE_CHOICES.map(({ id, label, title }) => (
              <button
                key={id}
                type="button"
                className="bubble-link"
                title={title}
                onClick={(e) => void snoozeReminder(e, id)}
                onKeyDown={ignoreHeldEnter}
              >
                {label}
              </button>
            ))}
          </div>
        )}
        {!reply && due?.reminder.missed && (
          <button
            type="button"
            className="bubble-link"
            title="Open the dashboard's Reminders page"
            onClick={() => window.buddy.reminders.openPage()}
          >
            Show them
          </button>
        )}
        {!reply && due && (
          <div className="bubble-row">
            {reminders.waiting.length > 1 && (
              <>
                <span className="bubble-note">
                  {due.place} of {reminders.waiting.length}
                </span>
                <button type="button" className="bubble-link" onClick={showNextReminder}>
                  Next
                </button>
              </>
            )}
            <button
              ref={dismiss}
              type="button"
              className="bubble-link"
              onClick={dismissReminder}
              onKeyDown={ignoreHeldEnter}
            >
              Dismiss
            </button>
          </div>
        )}
        <span className="bubble-tail" aria-hidden="true" />
      </div>
      {lookup && said && (
        <LookupCard
          ref={card}
          lookup={lookup}
          onClose={() => setLookup(null)}
          style={{
            left: cardAt?.left ?? 0,
            top: cardAt?.top ?? 0,
            width: cardAt?.width,
            visibility: cardAt ? undefined : 'hidden',
          }}
        />
      )}
      <span className="visually-hidden" role="status">
        {spoken}
      </span>

      <div
        ref={spriteRow}
        className="sprite-row"
        style={{ left: at.face.left, top: at.face.top }}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        onLostPointerCapture={() => {
          if (press.current) onPointerUp();
        }}
        onContextMenu={(e) => {
          e.preventDefault();
          window.buddy.showMenu();
        }}
        onPointerEnter={() => {
          setHovered(true);
          window.buddy.jarvis.warm();
        }}
        onPointerLeave={() => setHovered(false)}
      >
        <img className="sprite" src={face} alt="Koi" draggable={false} />
      </div>

      {at.caption && view && (
        <div className={`ly-her${at.caption.shared ? ' shared' : ''}`}>
          <LyricsDisplay
            lyrics={lyrics}
            look={look}
            slot={at.caption}
            cardStyle={herCardStyle(at.caption, view)}
          />
        </div>
      )}

      <form
        ref={form}
        className="panel input-panel"
        style={at.input}
        data-busy={busy}
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <textarea
          ref={inputRef}
          rows={1}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            // Enter sends and Shift+Enter starts a new line; Enter that picks an IME candidate does neither.
            if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return;
            e.preventDefault();
            void submit();
          }}
          onFocus={() => window.buddy.jarvis.warm()}
          placeholder={busy ? 'Working...' : 'Ask Koi…'}
          title='For example, "remind me to call Mum at 5" or "note: buy milk"'
          aria-label="Message"
          spellCheck={false}
        />
        {/* She is still busy; this stays in view once typing hides the placeholder. */}
        {busy && (
          <span className="busy-mark" aria-hidden="true" title="Still working on your last message">
            ...
          </span>
        )}
        {replying && (
          <button
            className="stop"
            type="button"
            onClick={stopReply}
            aria-label="Stop"
            title="Stop this reply (Esc)"
          />
        )}
        {/* At the end of the box rather than beside her face, where the bubble speaks from. */}
        <button
          ref={gear}
          className="gear"
          type="button"
          onClick={onOpenSettings}
          aria-label="Settings"
          title="Settings"
        >
          ⚙
        </button>
      </form>
    </div>
  );
}

/** What a double-clicked word means, floating over her reply. */
const LookupCard = forwardRef<
  HTMLDivElement,
  { lookup: Lookup; onClose: () => void; style: CSSProperties }
>(function LookupCard({ lookup, onClose, style }, ref) {
  const data = lookup.kind === 'done' ? lookup.data : null;
  const gloss = data?.definitions[0]?.entries[0]?.gloss;
  return (
    <div ref={ref} className="panel lookup-card" style={style} role="status">
      <div className="bubble-lookup-head">
        <span className="bubble-note" lang={data?.source || undefined}>
          {lookup.text}
          {data?.src_translit ? ` /${data.src_translit}/` : ''}
        </span>
        <button
          type="button"
          className="bubble-close"
          onClick={onClose}
          aria-label="Close translation"
        >
          ✕
        </button>
      </div>
      {lookup.kind === 'loading' && <span className="bubble-note">Translating...</span>}
      {lookup.kind === 'error' && <span className="bubble-note error">{lookup.message}</span>}
      {data && (
        <>
          <span className="bubble-lookup-main" lang={data.target}>
            {data.translation}
          </span>
          {data.translit && data.translit !== data.translation && (
            <span className="bubble-note">{data.translit}</span>
          )}
          {data.meanings.slice(0, 2).map((m) => (
            <span key={m.pos} className="bubble-lookup-line">
              <span className="bubble-note">{m.pos}</span>{' '}
              <span lang={data.target}>
                {m.terms
                  .slice(0, 4)
                  .map((t) => t.word)
                  .join(', ')}
              </span>
            </span>
          ))}
          {gloss && (
            <span className="bubble-lookup-line" lang={data.source || undefined}>
              {gloss}
            </span>
          )}
        </>
      )}
    </div>
  );
});

/** The pieces the music page is made of: icons, covers, rows and their menu. */
import { useEffect, useId, useState, type KeyboardEvent, type ReactNode } from 'react';

const FILLED = {
  play: 'M8 5.2v13.6a.8.8 0 0 0 1.2.7l11-6.8a.8.8 0 0 0 0-1.4l-11-6.8a.8.8 0 0 0-1.2.7z',
  pause: 'M7 5h3.4v14H7zM13.6 5H17v14h-3.4z',
  next: 'M5 5.5v13a.7.7 0 0 0 1.1.6L15 13v6h3V5h-3v6L6.1 4.9A.7.7 0 0 0 5 5.5z',
  previous: 'M19 5.5v13a.7.7 0 0 1-1.1.6L9 13v6H6V5h3v6l8.9-6.1a.7.7 0 0 1 1.1.6z',
  stop: 'M7 6h10a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1z',
  bars: 'M5 10h3v9H5zM10.5 5h3v14h-3zM16 12.5h3V19h-3z',
};

const DRAWN = {
  shuffle:
    'M3 7h3.5c5 0 6 10 11 10H21M3 17h3.5c1.6 0 2.8-1 3.8-2.4M21 7h-3.5c-1.6 0-2.8 1-3.8 2.4M18.5 4.5 21 7l-2.5 2.5M18.5 14.5 21 17l-2.5 2.5',
  plus: 'M12 5v14M5 12h14',
  check: 'm5 12.5 4.5 4.5L19 7.5',
  headphones:
    'M4 14v-2a8 8 0 0 1 16 0v2M4 14h3v6H5.5A1.5 1.5 0 0 1 4 18.5zM20 14h-3v6h1.5a1.5 1.5 0 0 0 1.5-1.5z',
  back: 'm15 5-7 7 7 7',
  more: 'M5.5 12h.01M12 12h.01M18.5 12h.01',
  find: 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM16.2 16.2 20 20',
  volume: 'M5 10v4h3l4 3.5v-11L8 10zM15.5 9.5a4 4 0 0 1 0 5',
  close: 'm7 7 10 10M17 7 7 17',
  note: 'M9 18V6l11-2v12M9 9l11-2M9 18a3 2 0 1 1-6 0 3 2 0 0 1 6 0M20 16a3 2 0 1 1-6 0 3 2 0 0 1 6 0',
};

export type IconName = keyof typeof FILLED | keyof typeof DRAWN;

export function Icon({ name }: { name: IconName }) {
  const filled = name in FILLED;
  return (
    <svg
      viewBox="0 0 24 24"
      className={`ms-icon ${filled ? 'filled' : name === 'more' ? 'dots' : ''}`}
      aria-hidden="true"
    >
      <path d={filled ? FILLED[name as keyof typeof FILLED] : DRAWN[name as keyof typeof DRAWN]} />
    </svg>
  );
}

export function IconButton({
  icon,
  label,
  onClick,
  pressed,
  main = false,
}: {
  icon: IconName;
  label: string;
  onClick: () => void;
  /** For a button that stays on or off. */
  pressed?: boolean;
  main?: boolean;
}) {
  return (
    <button
      type="button"
      className={main ? 'ms-round main' : 'ms-round'}
      aria-label={label}
      aria-pressed={pressed}
      title={label}
      onClick={onClick}
    >
      <Icon name={icon} />
    </button>
  );
}

/** A song's or playlist's picture, or a note when there is none. */
export function Cover({ src, playing = false }: { src: string; playing?: boolean }) {
  const [broken, setBroken] = useState('');
  return (
    <span className={playing ? 'ms-cover playing' : 'ms-cover'}>
      {src && broken !== src ? (
        <img
          src={src}
          alt=""
          width={40}
          height={40}
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => setBroken(src)}
        />
      ) : (
        <Icon name="note" />
      )}
      {playing && <Icon name="bars" />}
    </span>
  );
}

export function Row({
  title,
  note,
  cover,
  current = false,
  playing = false,
  held = false,
  label,
  onOpen,
  item,
  children,
}: {
  title: string;
  note: ReactNode;
  cover: string;
  /** It is the one playing or paused. */
  current?: boolean;
  playing?: boolean;
  /** Its actions stay in view, not only under the pointer. */
  held?: boolean;
  /** What pressing the row does. */
  label: string;
  onOpen: () => void;
  /** Marks the row, to find it again after it moved. */
  item?: string;
  children: ReactNode;
}) {
  return (
    <li className={`ms-row${current ? ' current' : ''}${held ? ' held' : ''}`} data-item={item}>
      <button type="button" className="ms-open" aria-label={label} title={title} onClick={onOpen}>
        <Cover src={cover} playing={playing} />
        <span className="ms-names">
          <b>{title}</b>
          <small>{note}</small>
        </span>
      </button>
      <span className="ms-actions">{children}</span>
    </li>
  );
}

/** More things to do with a row. The buttons inside close it. */
export function RowMenu({
  label,
  icon = 'more',
  children,
}: {
  label: string;
  icon?: IconName;
  children: ReactNode;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const keys = (e: KeyboardEvent<HTMLElement>) => {
    const menu = document.getElementById(id);
    if (e.key !== 'Escape' || !menu?.matches(':popover-open')) return;
    // The panel itself also closes with Escape.
    e.stopPropagation();
    menu.hidePopover();
  };
  return (
    <span onKeyDown={keys}>
      <button
        type="button"
        className="ms-round"
        popoverTarget={id}
        aria-label={label}
        title={label}
      >
        <Icon name={icon} />
      </button>
      <span
        id={id}
        popover="auto"
        className="ms-menu"
        onBeforeToggle={(e) => setOpen(e.newState === 'open')}
        onClick={() => document.getElementById(id)?.hidePopover()}
      >
        {open && children}
      </span>
    </span>
  );
}

/** What a previewed row says under its title. `left` is null until it plays. */
export function PreviewNote({ left, at }: { left: number | null; at: number }) {
  const since = useSeconds(left !== null, at);
  return (
    <span className="ms-sample">
      {left === null
        ? 'Finding a preview…'
        : `Preview, ${Math.max(0, Math.ceil(left - since))} s left`}
    </span>
  );
}

/** Seconds since `at`, counted here so the time moves between looks at Jarvis. */
export function useSeconds(running: boolean, at: number): number {
  const [now, setNow] = useState(at);
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => setNow(performance.now()), 500);
    return () => window.clearInterval(timer);
  }, [running]);
  return running ? Math.max(0, now - at) / 1000 : 0;
}

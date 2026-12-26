import { useCallback, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react';
import { Check, Ellipsis, ExternalLink, RotateCcw, Star, ThumbsDown, ThumbsUp, Trash2, Undo2 } from 'lucide-react';
import { usePopover } from '../../hooks/usePopover';
import type { Rating, Reel, Topic } from '../../lib/igdigest-api';
import { ageText, clockText, dateText, deletionText, topicHue, topicKey, topicName } from '../../lib/igdigest-view';
import { keepFocus } from './Library';
import { InlineText, VerdictBadge } from './ReelParts';
import { ReelThumbnail } from './ReelThumbnail';

export { VerdictBadge };

/** What stands in for a picture the reel does not have: its title on its topic's colour. */
export function Poster({ reel, topics, mini }: { reel: Reel; topics: Topic[]; mini?: boolean }) {
  const hue = topicHue(topicKey(reel, topics));
  return (
    <span className={`np${hue === null ? ' grey' : ''}${mini ? ' mini' : ''}`} style={{ '--h': hue ?? 0 } as CSSProperties} aria-hidden="true">
      <span>{mini ? [...reel.title.trim()][0] : reel.title}</span>
    </span>
  );
}

/** What a tile's menu can do. Each resolves when the server has answered. */
export interface TileActions {
  onWatched: (reel: Reel, watched: boolean) => unknown;
  onRate: (reel: Reel, rating: Rating) => unknown;
  onRemove: (reel: Reel) => unknown;
  onRestore: (reel: Reel) => unknown;
}

/** Watched, like, dislike and remove without opening the reel, so none of them marks it as watched. */
function TileMenu({ reel, actions }: { reel: Reel; actions: TileActions }) {
  const [open, setOpen] = useState(false);
  const [atEnd, setAtEnd] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const close = useCallback(() => setOpen(false), []);
  usePopover(box, trigger, open, close);

  const run = (action: () => unknown) => () => {
    const tile = box.current?.closest('li');
    const beside = (tile?.nextElementSibling ?? tile?.previousElementSibling)?.querySelector<HTMLElement>('.open');
    const button = trigger.current;
    close();
    button?.focus();
    // When the reel leaves this list, the keyboard goes to the reel beside it. The list is drawn
    // again a little after the action ends, so look for up to half a second.
    const follow = (frames: number) =>
      requestAnimationFrame(() => {
        if (button?.isConnected) {
          if (frames > 0 && document.activeElement === button) follow(frames - 1);
        } else if (!document.activeElement || document.activeElement === document.body) beside?.focus();
      });
    void Promise.resolve(action()).then(() => follow(30));
  };

  // Up and Down walk the menu, as Tab does; Home and End jump to its ends.
  const walk = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = { ArrowDown: 1, ArrowUp: -1, Home: 0, End: 0 }[e.key];
    if (step === undefined) return;
    const items = [...e.currentTarget.querySelectorAll<HTMLElement>('.mi')];
    const at = items.indexOf(document.activeElement as HTMLElement);
    const to = e.key === 'Home' ? 0 : e.key === 'End' ? items.length - 1 : (at + step + items.length) % items.length;
    e.preventDefault();
    items[to]?.focus();
  };

  return (
    <div ref={box}>
      <button
        ref={trigger}
        type="button"
        className="dots"
        aria-haspopup="true"
        aria-expanded={open}
        aria-label={`More for: ${reel.title}`}
        onClick={() => {
          const at = trigger.current?.getBoundingClientRect();
          setAtEnd(!!at && at.left + 272 > document.documentElement.clientWidth);
          setOpen((o) => !o);
        }}
      >
        <Ellipsis size={20} aria-hidden="true" />
      </button>
      {open && (
        <div className={`menu pop${atEnd ? ' end' : ''}`} onMouseDown={keepFocus} onKeyDown={walk}>
          {reel.removed_at ? (
            <button type="button" className="mi" autoFocus onClick={run(() => actions.onRestore(reel))}>
              <RotateCcw size={16} aria-hidden="true" />
              Restore
            </button>
          ) : (
            <>
              <button type="button" className="mi" autoFocus onClick={run(() => actions.onWatched(reel, !reel.watched))}>
                {reel.watched ? <Undo2 size={16} aria-hidden="true" /> : <Check size={16} aria-hidden="true" />}
                {reel.watched ? 'Mark as new' : 'Mark as watched'}
              </button>
              <button type="button" className="mi" aria-pressed={reel.rating === 'up'} onClick={run(() => actions.onRate(reel, reel.rating === 'up' ? null : 'up'))}>
                <ThumbsUp size={16} aria-hidden="true" />
                More like this
              </button>
              <button type="button" className="mi" onClick={run(() => actions.onRate(reel, 'down'))}>
                <ThumbsDown size={16} aria-hidden="true" />
                Fewer like this, and remove it
              </button>
              <div className="gap" />
              <button type="button" className="mi" onClick={run(() => actions.onRemove(reel))}>
                <Trash2 size={16} aria-hidden="true" />
                Remove
              </button>
            </>
          )}
          <a className="mi" href={reel.url} target="_blank" rel="noopener noreferrer" onClick={close}>
            <ExternalLink size={16} aria-hidden="true" />
            Open on Instagram
          </a>
        </div>
      )}
    </div>
  );
}

export interface TileProps {
  reel: Reel;
  topics: Topic[];
  /** Opened on this visit and still shown under New. */
  seen?: boolean;
  /** Shown when the grid mixes topics. */
  showTopic?: boolean;
  /** The summary in Hong Kong Chinese where the reel has one. */
  chinese?: boolean;
  /** Days a removed reel can still be restored; set only in the Removed list. */
  undoDays?: number;
  onOpen: (reel: Reel) => void;
  onStar?: (reel: Reel, starred: boolean) => void;
  actions?: TileActions;
}

/** One reel in the grid: picture, title, rating, length and age, and the start of the takeaway. */
export function Tile({ reel, topics, seen, showTopic, chinese, undoDays, onOpen, onStar, actions }: TileProps) {
  const length = clockText(reel.duration);
  const age = ageText(reel.collected_at);
  const topic = showTopic && !seen ? topicName(topicKey(reel, topics), topics) : '';
  const zh = chinese && reel.takeaway_zh ? reel.takeaway_zh : null;
  return (
    <li className={`card${seen ? ' is-seen' : ''}`}>
      <button type="button" className="open" data-reel={reel.id} data-kbd-item="" onClick={() => onOpen(reel)}>
        <span className="pic">
          <ReelThumbnail path={reel.thumbnail_url} fallback={<Poster reel={reel} topics={topics} />} />
        </span>
        <span className="t">{reel.title}</span>
        <span className="meta">
          {seen && (
            <>
              <span className="seen">
                <Check size={12} aria-hidden="true" />
                Opened
              </span>
              {' · '}
            </>
          )}
          <span className={`v-${reel.verdict}`}>{reel.verdict}</span>
          {length && ` · ${length}`}
          {age && (
            <>
              {' · '}
              <span title={`Collected ${dateText(reel.collected_at)}`}>
                <span aria-hidden="true">{age}</span>
                <span className="vh">collected {dateText(reel.collected_at)}</span>
              </span>
            </>
          )}
          {topic && ` · ${topic}`}
        </span>
        <span className="s" lang={zh ? 'zh-HK' : undefined}>
          {undoDays !== undefined ? deletionText(reel.removed_at, undoDays) : <InlineText text={zh ?? reel.takeaway} />}
        </span>
      </button>
      {onStar && (
        <button
          type="button"
          className="star"
          aria-pressed={!!reel.starred}
          aria-label={`Star: ${reel.title}`}
          onClick={() => onStar(reel, !reel.starred)}
        >
          <Star size={20} aria-hidden="true" />
        </button>
      )}
      {actions && <TileMenu reel={reel} actions={actions} />}
    </li>
  );
}

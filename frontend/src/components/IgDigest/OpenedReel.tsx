import { useEffect, useRef, useState, type CSSProperties, type DragEvent, type ReactNode } from 'react';
import { ArrowDown, ArrowLeft, ArrowUp, Check, ExternalLink, PanelLeft, RotateCcw, Star, ThumbsDown, ThumbsUp, Trash2, Undo2, X } from 'lucide-react';
import { VERDICTS, type Rating, type Reel, type Topic, type Verdict } from '../../lib/igdigest-api';
import {
  MAX_WIDTH,
  MIN_WIDTH,
  PART_NAMES,
  READY_LAYOUTS,
  ZONES,
  ZONE_NAMES,
  clockText,
  dateText,
  deletionText,
  movePart,
  sourceText,
  topicKey,
  topicName,
  type Layout,
  type Part,
  type Zone,
} from '../../lib/igdigest-view';
import { Poster } from './ReelCard';
import { InlineText } from './ReelParts';
import { ReelThumbnail } from './ReelThumbnail';

export interface OpenedReelProps {
  reel: Reel;
  topics: Topic[];
  layout: Layout;
  /** The other reels of the same topic: still new first, then watched. */
  fresh: Reel[];
  watched: Reel[];
  undoDays: number;
  onClose: () => void;
  onOpen: (reel: Reel) => void;
  onLayout: (layout: Layout) => void;
  onStar: (reel: Reel, starred: boolean) => void;
  onWatched: (reel: Reel, watched: boolean) => void;
  onRate: (reel: Reel, rating: Rating) => void;
  onRemove: (reel: Reel) => void;
  onRestore: (reel: Reel) => void;
  onRelabel: (reel: Reel, labels: { verdict?: Verdict; category?: string }) => void;
}

/** One reel, read instead of watched. Its parts sit in columns the user can rearrange. */
export function OpenedReel(p: OpenedReelProps) {
  const { reel, topics, layout } = p;
  const [arranging, setArranging] = useState(false);
  const [drag, setDrag] = useState<Part | null>(null);
  const [hot, setHot] = useState<{ zone: Zone; part?: Part; after?: boolean } | null>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const gone = !!reel.removed_at;
  const key = topicKey(reel, topics);

  const facts = [
    gone && deletionText(reel.removed_at, p.undoDays),
    reel.watch_full && 'Worth watching in full',
    dateText(reel.collected_at) && `Collected ${dateText(reel.collected_at)}`,
    sourceText(reel.source),
    reel.judged_from && `Judged from ${reel.judged_from}`,
  ].filter(Boolean);

  useEffect(() => title.current?.focus({ preventScroll: true }), [reel.id]);

  const parts: Record<Part, ReactNode> = {
    take: (
      <>
        <h1 className="ttl" tabIndex={-1} ref={title}>
          {reel.title}
        </h1>
        <div className="meta">
          <label>
            <span className="vh">Rating</span>
            <select className={`v-${reel.verdict}`} value={reel.verdict} disabled={gone} onChange={(e) => p.onRelabel(reel, { verdict: e.target.value as Verdict })}>
              {VERDICTS.map((v) => (
                <option key={v} value={v}>
                  {v}
                  {reel.ai_verdict === v ? ' (judge)' : ''}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span className="vh">Topic</span>
            <select value={key} disabled={gone} onChange={(e) => p.onRelabel(reel, { category: e.target.value })}>
              {topics.map((t) => (
                <option key={t.key} value={t.key}>
                  {t.name}
                  {reel.ai_category === t.key ? ' (judge)' : ''}
                </option>
              ))}
            </select>
          </label>
          {reel.duration ? <span>{clockText(reel.duration)}</span> : null}
          {reel.creator && <span>@{reel.creator}</span>}
        </div>
        <p className="tk" lang="en-GB">
          <InlineText text={reel.takeaway} />
        </p>
        {reel.takeaway_zh && (
          <p className="zh" lang="zh-HK">
            <InlineText text={reel.takeaway_zh} />
          </p>
        )}
        {facts.length > 0 && <p className="facts">{facts.join(' · ')}</p>}
      </>
    ),
    points: reel.insights.length ? (
      <>
        <h3>Key points</h3>
        <ul>
          {reel.insights.map((x, i) => (
            <li key={i}>
              <InlineText text={x} />
            </li>
          ))}
        </ul>
      </>
    ) : null,
    care: reel.caution ? (
      <>
        <h3>Be careful</h3>
        <p>
          <InlineText text={reel.caution} />
        </p>
      </>
    ) : null,
    recipe:
      reel.recipe || reel.action ? (
        <>
          {reel.recipe && (
            <>
              <h3>Recipe</h3>
              {(reel.recipe.serves || reel.recipe.time) && (
                <p className="recipe-facts">{[reel.recipe.serves && `Serves ${reel.recipe.serves}`, reel.recipe.time].filter(Boolean).join(' · ')}</p>
              )}
              <h4>Ingredients</h4>
              <ul>
                {reel.recipe.ingredients.map((x, i) => (
                  <li key={i}>{x}</li>
                ))}
              </ul>
              <h4>Steps</h4>
              <ol>
                {reel.recipe.steps.map((x, i) => (
                  <li key={i}>{x}</li>
                ))}
              </ol>
            </>
          )}
          {reel.action && (
            <>
              <h3>Try this</h3>
              <p>
                <InlineText text={reel.action} />
              </p>
            </>
          )}
        </>
      ) : null,
    acts: gone ? (
      <div className="acts">
        <button type="button" className="btn" onClick={() => p.onRestore(reel)}>
          <RotateCcw size={16} aria-hidden="true" />
          Restore
        </button>
      </div>
    ) : (
      <div className="acts">
        <div className="row">
          <button type="button" className="icon" aria-pressed={!!reel.starred} aria-label="Star" title={reel.starred ? 'Remove the star' : 'Star'} onClick={() => p.onStar(reel, !reel.starred)}>
            <Star size={18} aria-hidden="true" />
          </button>
          <button
            type="button"
            className="icon"
            aria-label={reel.watched ? 'Mark as new' : 'Mark as watched'}
            title={reel.watched ? 'Mark as new' : 'Mark as watched'}
            onClick={() => p.onWatched(reel, !reel.watched)}
          >
            {reel.watched ? <Undo2 size={18} aria-hidden="true" /> : <Check size={18} aria-hidden="true" />}
          </button>
          <button type="button" className="icon" aria-pressed={reel.rating === 'up'} aria-label="More like this" title="More like this" onClick={() => p.onRate(reel, reel.rating === 'up' ? null : 'up')}>
            <ThumbsUp size={18} aria-hidden="true" />
          </button>
          <button type="button" className="icon" aria-label="Fewer like this, and remove it" title="Fewer like this, and remove it" onClick={() => p.onRate(reel, 'down')}>
            <ThumbsDown size={18} aria-hidden="true" />
          </button>
          <button type="button" className="icon apart" aria-label="Remove" title="Remove" onClick={() => p.onRemove(reel)}>
            <Trash2 size={18} aria-hidden="true" />
          </button>
        </div>
        <a className="link ext" href={reel.url} target="_blank" rel="noopener noreferrer">
          Open on Instagram
          <ExternalLink size={13} aria-hidden="true" />
        </a>
      </div>
    ),
    // A reel without a picture has nothing to show here, so the part is left out.
    pic: reel.thumbnail_url ? (
      <a className="shot" href={reel.url} target="_blank" rel="noopener noreferrer" aria-label="Open on Instagram" title="Open on Instagram">
        <ReelThumbnail path={reel.thumbnail_url} />
      </a>
    ) : null,
    others:
      p.fresh.length + p.watched.length > 1 ? (
        <>
          <h3>More in {topicName(key, topics)}</h3>
          <div className="os">
            {[...p.fresh, null, ...p.watched].map((x, i) =>
              x ? (
                <button
                  key={x.id}
                  type="button"
                  className={`${p.watched.includes(x) ? 'w' : 'n'}${x.id === reel.id ? ' on' : ''}`}
                  title={x.title}
                  aria-label={`${x.title}${p.watched.includes(x) ? ', watched' : ''}`}
                  aria-current={x.id === reel.id ? 'true' : undefined}
                  onClick={() => p.onOpen(x)}
                >
                  <ReelThumbnail path={x.thumbnail_url} fallback={<Poster reel={x} topics={topics} mini />} />
                </button>
              ) : p.fresh.length && p.watched.length ? (
                <i key={`gap-${i}`} />
              ) : null,
            )}
          </div>
        </>
      ) : null,
  };

  const move = (part: Part, zone: Zone | 'off', index: number) => p.onLayout(movePart(layout, part, zone, index));
  const drop = (e: DragEvent, zone: Zone) => {
    if (!drag) return;
    e.preventDefault();
    const at = hot?.part ? layout[zone].indexOf(hot.part) + (hot.after ? 1 : 0) : layout[zone].length;
    move(drag, zone, at);
    setDrag(null);
    setHot(null);
  };
  const over = (e: DragEvent, zone: Zone) => {
    if (!drag) return;
    e.preventDefault();
    const el = (e.target as HTMLElement).closest<HTMLElement>('[data-part]');
    if (!el || el.dataset.part === drag) return setHot({ zone });
    const box = el.getBoundingClientRect();
    const after = zone === 'b' ? e.clientX > box.x + box.width / 2 : e.clientY > box.y + box.height / 2;
    setHot({ zone, part: el.dataset.part as Part, after });
  };

  const block = (part: Part, zone: Zone) => {
    const body = parts[part];
    if (!arranging) return body ? <div key={part} className={`k k-${part}`}>{body}</div> : null;
    const name = PART_NAMES[part];
    const mark = hot?.part === part ? (hot.after ? ' af' : ' bf') : '';
    return (
      <div
        key={part}
        className={`k k-${part}${drag === part ? ' lift' : ''}${mark}`}
        data-part={part}
        draggable
        onDragStart={(e) => {
          e.dataTransfer.effectAllowed = 'move';
          e.dataTransfer.setData('text/plain', part);
          setDrag(part);
        }}
        onDragEnd={() => {
          setDrag(null);
          setHot(null);
        }}
      >
        <div className="tag">
          <span>{name}</span>
          <button type="button" className="icon" aria-label={`Move ${name} earlier`} onClick={() => move(part, zone, layout[zone].indexOf(part) - 1)}>
            <ArrowUp size={16} aria-hidden="true" />
          </button>
          <button type="button" className="icon" aria-label={`Move ${name} later`} onClick={() => move(part, zone, layout[zone].indexOf(part) + 2)}>
            <ArrowDown size={16} aria-hidden="true" />
          </button>
          <select aria-label={`Where ${name} sits`} value={zone} onChange={(e) => move(part, e.target.value as Zone, layout[e.target.value as Zone].length)}>
            {ZONES.map((z) => (
              <option key={z} value={z}>
                {ZONE_NAMES[z].split(' ')[0]}
              </option>
            ))}
          </select>
          <button type="button" className="icon" aria-label={`Hide ${name}`} onClick={() => move(part, 'off', 0)}>
            <X size={16} aria-hidden="true" />
          </button>
        </div>
        {body ?? <p>This Reel has none.</p>}
      </div>
    );
  };
  const zone = (z: Zone, cls: string, width?: number) => {
    const shown = layout[z].map((part) => block(part, z)).filter(Boolean);
    if (!arranging && !shown.length && z !== 'm') return null;
    return (
      <div
        className={`${cls}${layout[z].length ? '' : ' no'}${hot?.zone === z && !hot.part ? ' hot' : ''}`}
        style={width ? ({ '--w': `${width}px` } as CSSProperties) : undefined}
        onDragOver={(e) => over(e, z)}
        onDrop={(e) => drop(e, z)}
      >
        {shown}
        {arranging && !layout[z].length && <p className="vacant">Nothing here. Drag a part in.</p>}
      </div>
    );
  };
  const handle = (side: 'l' | 'r') => {
    const prop = side === 'l' ? 'wl' : 'wr';
    const sign = side === 'l' ? 1 : -1;
    const set = (w: number) => p.onLayout({ ...layout, [prop]: Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, Math.round(w))) });
    if (!arranging) return <div className="dv" />;
    return (
      <div
        className="dv"
        role="separator"
        aria-orientation="vertical"
        tabIndex={0}
        aria-label={`Width of the ${side === 'l' ? 'left' : 'right'} column`}
        aria-valuenow={layout[prop]}
        aria-valuemin={MIN_WIDTH}
        aria-valuemax={MAX_WIDTH}
        onKeyDown={(e) => {
          const step = e.key === 'ArrowLeft' ? -20 : e.key === 'ArrowRight' ? 20 : 0;
          if (!step) return;
          e.preventDefault();
          set(layout[prop] + step * sign);
        }}
        onPointerDown={(e) => {
          const el = e.currentTarget;
          const from = e.clientX;
          const start = layout[prop];
          el.setPointerCapture(e.pointerId);
          const onMove = (m: PointerEvent) => set(start + (m.clientX - from) * sign);
          el.addEventListener('pointermove', onMove);
          el.addEventListener('pointerup', () => el.removeEventListener('pointermove', onMove), { once: true });
        }}
      />
    );
  };
  const left = zone('l', 'z zl', layout.wl);
  const right = zone('r', 'z zr', layout.wr);

  return (
    <article className={`op${arranging ? ' arr' : ''}`}>
      {arranging ? (
        <div className="bar">
          <p>
            Drag a part, or use its buttons.<span className="wide-only"> Drag a grey handle to change a width.</span>
          </p>
          {Object.keys(READY_LAYOUTS).map((name) => (
            <button key={name} type="button" className="btn" onClick={() => p.onLayout(structuredClone(READY_LAYOUTS[name]))}>
              {name}
            </button>
          ))}
          {layout.off.map((part) => (
            <button key={part} type="button" className="btn" onClick={() => move(part, 'm', layout.m.length)}>
              Show {PART_NAMES[part]}
            </button>
          ))}
          <button type="button" className="btn r" onClick={() => setArranging(false)}>
            <Check size={16} aria-hidden="true" />
            Done
          </button>
        </div>
      ) : (
        <div className="bar">
          <button type="button" className="btn" onClick={p.onClose}>
            <ArrowLeft size={16} aria-hidden="true" />
            Back
          </button>
          <button type="button" className="btn r arrange" onClick={() => setArranging(true)}>
            <PanelLeft size={16} aria-hidden="true" />
            Arrange
          </button>
        </div>
      )}
      <div className="zones">
        {left}
        {left && handle('l')}
        {zone('m', 'z zm')}
        {right && handle('r')}
        {right}
      </div>
      {zone('b', 'zb')}
    </article>
  );
}

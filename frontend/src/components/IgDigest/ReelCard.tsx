import { Fragment, type ReactNode } from 'react';
import {
  ExternalLink,
  Eye,
  EyeOff,
  ThumbsUp,
  ThumbsDown,
  Trash2,
  RotateCcw,
  AlertTriangle,
  Lightbulb,
  ChefHat,
  ChevronDown,
} from 'lucide-react';
import { Button } from '../ui/button';
import { ReelThumbnail } from './ReelThumbnail';
import { CATEGORIES, VERDICTS, type Recipe, type Reel, type Rating, type Verdict } from '../../lib/igdigest-api';

export const VERDICT_COLOURS: Record<Verdict, string> = {
  Gold: 'var(--color-accent-amber)',
  Silver: 'var(--color-text-secondary)',
  Bronze: 'color-mix(in srgb, var(--color-accent-amber) 55%, var(--color-error))',
};

export function VerdictBadge({ verdict }: { verdict: Verdict }) {
  const colour = VERDICT_COLOURS[verdict];
  return (
    <span
      className="inline-flex items-center px-1.5 py-0.5 rounded text-[11px] font-semibold"
      style={{ color: colour, background: `color-mix(in srgb, ${colour} 14%, transparent)` }}
    >
      {verdict}
    </span>
  );
}

/** Renders `**bold**` and `` `code` `` inside judged text; everything else stays plain. */
export function InlineText({ text }: { text: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).filter(Boolean);
  return (
    <>
      {parts.map((p, i) => {
        if (p.startsWith('**') && p.endsWith('**')) return <strong key={i}>{p.slice(2, -2)}</strong>;
        if (p.startsWith('`') && p.endsWith('`'))
          return (
            <code key={i} className="px-1 rounded text-[0.85em]" style={{ background: 'var(--color-code-bg)' }}>
              {p.slice(1, -1)}
            </code>
          );
        return <Fragment key={i}>{p}</Fragment>;
      })}
    </>
  );
}

const TAKEAWAY_LANGS = [
  { key: 'takeaway', lang: 'en-GB' },
  { key: 'takeaway_zh', lang: 'zh-HK' },
] as const;

/** The takeaway in English and, once translated, Hong Kong Chinese, one line each. */
export function BilingualTakeaway({
  reel,
  className = 'text-sm',
  colour = 'var(--color-text-secondary)',
}: {
  reel: Pick<Reel, 'takeaway' | 'takeaway_zh'>;
  className?: string;
  colour?: string;
}) {
  return (
    <div className="space-y-1.5">
      {TAKEAWAY_LANGS.map(({ key, lang }) => {
        const text = reel[key];
        if (!text) return null;
        return (
          <p key={key} lang={lang} className={className} style={{ color: colour }}>
            <InlineText text={text} />
          </p>
        );
      })}
    </div>
  );
}

/** A label that looks like a badge but is a native select, so it works with the keyboard as is. */
function LabelSelect({
  label,
  value,
  options,
  judged,
  colour,
  onChange,
}: {
  label: string;
  value: string;
  options: readonly string[];
  /** The judge's original value, marked in the list once the user has changed it. */
  judged?: string | null;
  colour: string;
  onChange: (value: string) => void;
}) {
  return (
    <span className="relative inline-flex items-center">
      <select
        aria-label={label}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="appearance-none cursor-pointer rounded pl-1.5 pr-4 py-0.5 text-[11px] font-semibold border-0"
        style={{ color: colour, background: `color-mix(in srgb, ${colour} 14%, transparent)` }}
      >
        {options.map((o) => (
          <option key={o} value={o} style={{ color: 'var(--color-text)', background: 'var(--color-surface)' }}>
            {judged && judged === o && judged !== value ? `${o} (judge)` : o}
          </option>
        ))}
      </select>
      <ChevronDown
        size={10}
        aria-hidden="true"
        className="pointer-events-none absolute right-1"
        style={{ color: colour }}
      />
    </span>
  );
}

export function Section({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <div className="mt-3">
      <div className="flex items-center gap-1.5 text-xs font-medium mb-1" style={{ color: 'var(--color-text-secondary)' }}>
        {icon}
        {title}
      </div>
      <div className="text-sm" style={{ color: 'var(--color-text)' }}>
        {children}
      </div>
    </div>
  );
}

export function RecipeBlock({ recipe }: { recipe: Recipe }) {
  return (
    <>
      {(recipe.serves || recipe.time) && (
        <p className="text-xs mb-1.5" style={{ color: 'var(--color-text-secondary)' }}>
          {[recipe.serves && `Serves ${recipe.serves}`, recipe.time].filter(Boolean).join(' · ')}
        </p>
      )}
      <ul className="list-disc pl-5 space-y-0.5">
        {recipe.ingredients.map((x, i) => (
          <li key={i}>{x}</li>
        ))}
      </ul>
      <ol className="list-decimal pl-5 space-y-1 mt-2">
        {recipe.steps.map((x, i) => (
          <li key={i}>{x}</li>
        ))}
      </ol>
    </>
  );
}

export interface ReelCardProps {
  reel: Reel;
  onToggleWatched?: (reel: Reel) => void;
  onRate?: (reel: Reel, rating: Rating) => void;
  onRemove?: (reel: Reel) => void;
  onRestore?: (reel: Reel) => void;
  onRelabel?: (reel: Reel, labels: { verdict?: Verdict; category?: string }) => void;
}

function formatDate(iso: string | null): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}

export function ReelCard({ reel, onToggleWatched, onRate, onRemove, onRestore, onRelabel }: ReelCardProps) {
  const removed = Boolean(reel.removed_at);
  const editable = Boolean(onRelabel) && !removed;
  const hasDetails = reel.insights.length > 0 || reel.action || reel.caution || reel.recipe;
  const meta = [editable ? null : reel.category, reel.creator ? `@${reel.creator}` : null, formatDate(reel.collected_at)]
    .filter(Boolean)
    .join(' · ');

  return (
    <article
      className="hud-panel p-4 flex gap-4"
      style={{ opacity: reel.watched && !removed ? 0.8 : 1 }}
      aria-label={reel.title}
      tabIndex={-1}
      data-kbd-item=""
    >
      <a href={reel.url} target="_blank" rel="noopener noreferrer" tabIndex={-1} aria-hidden="true">
        <ReelThumbnail path={reel.thumbnail_url} className="w-[72px] h-[128px]" />
      </a>

      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 flex-wrap">
          {editable ? (
            <>
              <LabelSelect
                label="Verdict"
                value={reel.verdict}
                options={VERDICTS}
                judged={reel.ai_verdict}
                colour={VERDICT_COLOURS[reel.verdict]}
                onChange={(v) => onRelabel?.(reel, { verdict: v as Verdict })}
              />
              <LabelSelect
                label="Category"
                value={reel.category}
                options={CATEGORIES}
                judged={reel.ai_category}
                colour="var(--color-text-secondary)"
                onChange={(c) => onRelabel?.(reel, { category: c })}
              />
            </>
          ) : (
            <VerdictBadge verdict={reel.verdict} />
          )}
          {reel.watched && (
            <span className="text-[11px]" style={{ color: 'var(--color-text-tertiary)' }}>
              Watched
            </span>
          )}
          <span className="text-xs truncate" style={{ color: 'var(--color-text-tertiary)' }}>
            {meta}
          </span>
        </div>

        <h3 className="text-sm font-semibold mt-1.5" style={{ color: 'var(--color-text)' }}>
          {reel.title}
        </h3>
        <div className="mt-1">
          <BilingualTakeaway reel={reel} />
        </div>

        {hasDetails && (
          <details className="mt-2 group">
            <summary
              className="text-xs cursor-pointer select-none w-fit"
              style={{ color: 'var(--color-accent)' }}
            >
              {reel.recipe ? 'Details and recipe' : 'Details'}
            </summary>
            {reel.insights.length > 0 && (
              <ul className="mt-2 list-disc pl-5 space-y-1 text-sm" style={{ color: 'var(--color-text)' }}>
                {reel.insights.map((x, i) => (
                  <li key={i}>
                    <InlineText text={x} />
                  </li>
                ))}
              </ul>
            )}
            {reel.action && (
              <Section icon={<Lightbulb size={12} aria-hidden="true" />} title="Try this">
                <InlineText text={reel.action} />
              </Section>
            )}
            {reel.caution && (
              <Section
                icon={<AlertTriangle size={12} aria-hidden="true" style={{ color: 'var(--color-warning)' }} />}
                title="Be careful"
              >
                <InlineText text={reel.caution} />
              </Section>
            )}
            {reel.recipe && (
              <Section icon={<ChefHat size={12} aria-hidden="true" />} title="Recipe">
                <RecipeBlock recipe={reel.recipe} />
              </Section>
            )}
            {reel.judged_from && (
              <p className="text-[11px] mt-3" style={{ color: 'var(--color-text-tertiary)' }}>
                Judged from: {reel.judged_from}
              </p>
            )}
          </details>
        )}

        <div className="flex items-center gap-1 mt-3 flex-wrap">
          <a
            href={reel.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 h-7 px-2.5 rounded-lg text-[0.8rem] font-medium transition-colors"
            style={{ color: 'var(--color-accent)', background: 'var(--color-accent-subtle)' }}
          >
            <ExternalLink size={13} aria-hidden="true" />
            Open on Instagram
          </a>
          {removed ? (
            <Button variant="ghost" size="sm" className="px-3.5" onClick={() => onRestore?.(reel)}>
              <RotateCcw aria-hidden="true" />
              Restore
            </Button>
          ) : (
            <>
              <Button
                variant="ghost"
                size="sm"
                className="px-3.5"
                aria-pressed={reel.watched}
                onClick={() => onToggleWatched?.(reel)}
              >
                {reel.watched ? <EyeOff aria-hidden="true" /> : <Eye aria-hidden="true" />}
                {reel.watched ? 'Mark unwatched' : 'Mark watched'}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                className="px-3"
                aria-label="Thumbs up"
                aria-pressed={reel.rating === 'up'}
                title="More like this"
                onClick={() => onRate?.(reel, reel.rating === 'up' ? null : 'up')}
                style={reel.rating === 'up' ? { color: 'var(--color-success)' } : undefined}
              >
                <ThumbsUp className="size-4" aria-hidden="true" />
              </Button>
              <Button
                variant="ghost"
                size="sm"
                className="px-3"
                aria-label="Thumbs down"
                aria-pressed={reel.rating === 'down'}
                title="Less like this, and remove it"
                onClick={() => onRate?.(reel, reel.rating === 'down' ? null : 'down')}
                style={reel.rating === 'down' ? { color: 'var(--color-error)' } : undefined}
              >
                <ThumbsDown className="size-4" aria-hidden="true" />
              </Button>
              <Button
                variant="ghost"
                size="sm"
                className="px-3"
                aria-label="Remove from collection"
                title="Remove from collection"
                onClick={() => onRemove?.(reel)}
              >
                <Trash2 className="size-4" aria-hidden="true" />
              </Button>
            </>
          )}
        </div>
      </div>
    </article>
  );
}

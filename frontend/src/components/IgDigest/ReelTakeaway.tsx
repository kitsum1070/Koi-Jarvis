import { useRef, type ElementType } from 'react';
import { AlertTriangle, ExternalLink, Eye, Lightbulb, ListChecks, Loader2 } from 'lucide-react';
import { Button } from '../ui/button';
import { Dialog, DialogContent, DialogTitle } from '../ui/dialog';
import { BilingualTakeaway, InlineText, RecipeBlock, Section, VerdictBadge } from './ReelParts';
import type { Reel } from '../../lib/igdigest-api';

export interface ReelTakeawayProps {
  reel: Reel;
  onMarkWatched?: (reel: Reel) => void;
  busy?: boolean;
  /** Element for the title; the dialog passes its own title so it is announced. */
  TitleComponent?: ElementType;
}

/** The judged summary of a reel, with a small link to the reel itself at the end. */
export function ReelTakeaway({ reel, onMarkWatched, busy, TitleComponent = 'h2' }: ReelTakeawayProps) {
  const meta = [reel.category, reel.creator ? `@${reel.creator}` : null].filter(Boolean).join(' · ');

  return (
    <div className="min-w-0">
      <div className="pr-8">
        <div className="flex items-center gap-2 flex-wrap">
          <VerdictBadge verdict={reel.verdict} />
          <span className="text-xs truncate" style={{ color: 'var(--color-text-tertiary)' }}>
            {meta}
          </span>
        </div>
        <TitleComponent className="text-base font-semibold leading-snug mt-1.5" style={{ color: 'var(--color-text)' }}>
          {reel.title}
        </TitleComponent>
      </div>

      <div className="mt-3 rounded-lg p-3" style={{ background: 'var(--color-bg-secondary)' }}>
        <BilingualTakeaway reel={reel} className="text-[0.95rem] leading-relaxed" colour="var(--color-text)" />
      </div>

      {reel.insights.length > 0 && (
        <Section icon={<ListChecks size={12} aria-hidden="true" />} title="Key points">
          <ul className="list-disc pl-5 space-y-1">
            {reel.insights.map((x, i) => (
              <li key={i}>
                <InlineText text={x} />
              </li>
            ))}
          </ul>
        </Section>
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
        <details className="mt-3">
          <summary className="text-xs cursor-pointer select-none w-fit" style={{ color: 'var(--color-accent)' }}>
            Recipe
          </summary>
          <div className="mt-2 text-sm" style={{ color: 'var(--color-text)' }}>
            <RecipeBlock recipe={reel.recipe} />
          </div>
        </details>
      )}
      {reel.watch_full && (
        <p className="text-xs mt-3" style={{ color: 'var(--color-text-secondary)' }}>
          Worth watching in full: much of it is visual.
        </p>
      )}

      <div className="flex items-center justify-between gap-3 mt-4 flex-wrap">
        <span className="text-[11px]" style={{ color: 'var(--color-text-tertiary)' }}>
          {reel.judged_from ? `Judged from ${reel.judged_from}` : ''}
        </span>
        <div className="flex items-center gap-1">
          {onMarkWatched && !reel.watched && (
            <Button variant="ghost" size="xs" disabled={busy} onClick={() => onMarkWatched(reel)}>
              {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Eye aria-hidden="true" />}
              Mark watched
            </Button>
          )}
          <a
            href={reel.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 h-6 px-2 rounded-md text-xs font-medium transition-colors"
            style={{ color: 'var(--color-accent)', background: 'var(--color-accent-subtle)' }}
          >
            <ExternalLink size={11} aria-hidden="true" />
            Open reel
          </a>
        </div>
      </div>
    </div>
  );
}

export interface ReelTakeawayDialogProps extends Omit<ReelTakeawayProps, 'reel' | 'TitleComponent'> {
  reel: Reel | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function ReelTakeawayDialog({ reel, open, onOpenChange, ...rest }: ReelTakeawayDialogProps) {
  // Focus the dialog itself on open, so Enter cannot mark the reel watched by accident.
  const popupRef = useRef<HTMLDivElement>(null);
  return (
    <Dialog open={open && reel !== null} onOpenChange={(next) => onOpenChange(next)}>
      <DialogContent
        ref={popupRef}
        initialFocus={popupRef}
        className="sm:max-w-lg max-h-[85vh] overflow-y-auto p-5"
        style={{ background: 'var(--color-surface)', color: 'var(--color-text)' }}
      >
        {reel && <ReelTakeaway reel={reel} TitleComponent={DialogTitle} {...rest} />}
      </DialogContent>
    </Dialog>
  );
}

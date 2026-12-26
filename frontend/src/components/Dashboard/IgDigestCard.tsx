import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { Clapperboard } from 'lucide-react';
import { toast } from 'sonner';
import { ReelThumbnail } from '../IgDigest/ReelThumbnail';
import { VerdictBadge } from '../IgDigest/ReelCard';
import { ReelTakeawayDialog } from '../IgDigest/ReelTakeaway';
import { fetchUnwatchedHighlights, setWatched, type Reel } from '../../lib/igdigest-api';

export interface IgDigestHighlightsProps {
  reels: Reel[] | null;
  total: number;
  failed?: boolean;
  onOpenAll?: () => void;
  /** Called when a reel is clicked; the card shows its takeaway instead of opening Instagram. */
  onSelect?: (reel: Reel) => void;
}

/** Presentational part of the dashboard card, kept separate for testing. */
export function IgDigestHighlights({ reels, total, failed, onOpenAll, onSelect }: IgDigestHighlightsProps) {
  return (
    <div className="hud-panel px-[18px] py-4">
      <div className="flex items-center justify-between mb-4">
        <h2 className="flex items-center gap-2 text-[0.9375rem] font-semibold">
          <Clapperboard size={16} aria-hidden="true" style={{ color: 'var(--color-accent)' }} />
          Reels to watch
        </h2>
        {onOpenAll && (
          <button
            type="button"
            onClick={onOpenAll}
            className="text-[0.8125rem] underline underline-offset-2 cursor-pointer"
            style={{ color: 'var(--color-accent)' }}
          >
            {total > (reels?.length ?? 0) ? `See all ${total}` : 'Open collection'}
          </button>
        )}
      </div>

      {failed ? (
        <p className="text-sm" style={{ color: 'var(--color-text-tertiary)' }}>
          Could not load reels.
        </p>
      ) : reels === null ? (
        <div className="h-24 data-skeleton rounded-lg" style={{ background: 'var(--color-bg-secondary)' }} />
      ) : reels.length === 0 ? (
        <p className="text-sm" style={{ color: 'var(--color-text-tertiary)' }}>
          Nothing new to watch.
        </p>
      ) : (
        <ul className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          {reels.map((r) => (
            <li key={r.id}>
              <button
                type="button"
                aria-haspopup="dialog"
                onClick={() => onSelect?.(r)}
                className="flex gap-3 p-2 rounded-lg transition-colors h-full w-full text-left cursor-pointer bg-[var(--color-bg-secondary)] hover:bg-[var(--color-bg-tertiary)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--color-accent)]"
              >
                <ReelThumbnail path={r.thumbnail_url} className="w-12 h-[84px]" />
                <span className="flex-1 min-w-0">
                  <span className="flex items-center gap-1.5">
                    <VerdictBadge verdict={r.verdict} />
                  </span>
                  <span className="block text-sm font-medium mt-1 line-clamp-2" style={{ color: 'var(--color-text)' }}>
                    {r.title}
                  </span>
                  {r.creator && (
                    <span className="block text-xs mt-0.5 truncate" style={{ color: 'var(--color-text-tertiary)' }}>
                      @{r.creator}
                    </span>
                  )}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function IgDigestCard({ hideWhenEmpty = false }: { hideWhenEmpty?: boolean }) {
  const navigate = useNavigate();
  const [reels, setReels] = useState<Reel[] | null>(null);
  const [total, setTotal] = useState(0);
  const [failed, setFailed] = useState(false);
  const [selected, setSelected] = useState<Reel | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const mounted = useRef(true);

  const load = useCallback(() => {
    return fetchUnwatchedHighlights(4)
      .then((data) => {
        if (!mounted.current) return;
        setReels(data.reels);
        setTotal(data.total);
        setFailed(false);
      })
      .catch(() => {
        if (mounted.current) setFailed(true);
      });
  }, []);

  useEffect(() => {
    mounted.current = true;
    load();
    return () => {
      mounted.current = false;
    };
  }, [load]);

  const select = (reel: Reel) => {
    setSelected(reel);
    setOpen(true);
  };

  const markWatched = async (reel: Reel) => {
    setBusy(true);
    try {
      await setWatched(reel.id, true);
      if (!mounted.current) return;
      setOpen(false);
      setReels((prev) => prev?.filter((r) => r.id !== reel.id) ?? prev);
      toast.success('Marked as watched');
      load();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not update the reel');
    } finally {
      if (mounted.current) setBusy(false);
    }
  };

  if (hideWhenEmpty && (!reels || reels.length === 0)) return null;

  return (
    <>
      <IgDigestHighlights
        reels={reels}
        total={total}
        failed={failed}
        onOpenAll={() => navigate('/ig-digest')}
        onSelect={select}
      />
      <ReelTakeawayDialog
        reel={selected}
        open={open}
        onOpenChange={setOpen}
        onMarkWatched={markWatched}
        busy={busy}
      />
    </>
  );
}

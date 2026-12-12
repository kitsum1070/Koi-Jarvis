import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { Search, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { Input } from '../components/ui/input';
import { ReelCard } from '../components/IgDigest/ReelCard';
import {
  CATEGORIES,
  fetchIgDigestStatus,
  listReels,
  rateReel,
  relabelReel,
  removeReel,
  restoreReel,
  setWatched,
  type IgDigestSchedule,
  type IgDigestStatus,
  type Rating,
  type Reel,
  type Verdict,
} from '../lib/igdigest-api';

const FILTERS: Array<{ key: 'all' | Verdict; label: string }> = [
  { key: 'all', label: 'All' },
  { key: 'Gold', label: 'Gold' },
  { key: 'Silver', label: 'Silver' },
  { key: 'Bronze', label: 'Bronze' },
];

type View = 'collection' | 'removed';

export function statusLine(status: IgDigestStatus | null): string {
  if (!status) return '';
  const parts: string[] = [];
  if (status.last_run) {
    const d = new Date(status.last_run);
    if (!Number.isNaN(d.getTime())) {
      parts.push(
        `Last updated ${d.toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}`,
      );
    }
  }
  if (status.run.running) parts.push('Collecting now');
  else if (status.run.pending_now) parts.push(`${status.run.pending_now} waiting to be judged`);
  const next = nextCollection(status.schedule);
  if (next) parts.push(next);
  return parts.join(' · ');
}

function localDate(iso: string): Date | null {
  const [y, m, d] = iso.split('-').map(Number);
  if (!y || !m || !d) return null;
  return new Date(y, m - 1, d);
}

/** "Next collection 25 Nov", or nothing while automatic collection is paused. */
export function nextCollection(schedule: IgDigestSchedule | undefined, today: Date = new Date()): string {
  if (!schedule || schedule.paused.length) return '';
  if (schedule.restarting) return 'Collecting again at the next daily check';
  const due = localDate(schedule.next_run);
  if (!due) return '';
  const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  if (due <= start) return 'Next collection at the next daily check';
  return `Next collection ${due.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}`;
}

function shortDate(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
}

/** "Paused: 31 unwatched Gold and Silver (limit 15), nothing watched since 19 Nov", or null when not paused. */
export function pauseText(schedule: IgDigestSchedule | undefined): string | null {
  if (!schedule || !schedule.paused.length) return null;
  const why: string[] = [];
  if (schedule.paused.includes('limit')) {
    why.push(`${schedule.unwatched} unwatched Gold and Silver (limit ${schedule.max_unwatched})`);
  }
  if (schedule.paused.includes('idle')) {
    const since = shortDate(schedule.last_watched);
    why.push(since ? `nothing watched since ${since}` : 'nothing watched yet');
  }
  return `Paused: ${why.join(', ')}`;
}

/** The reason the last collection failed, unless it stopped for a sign-in (shown separately). */
export function collectFailure(status: IgDigestStatus | null): string | null {
  const message = status?.run.message ?? '';
  if (status?.run.login === 'needs you' || !message.startsWith('collect failed')) return null;
  // Drop the failing call's name ("BrowserContext.close: ") and keep the reason.
  return message.replace(/^collect failed:?\s*/, '').replace(/^[\w$]+\.[\w$]+:\s*/, '') || 'unknown error';
}

const DEFAULT_LOGIN_COMMAND = 'jarvis igdigest login --show';

/** Splits a collector stop message ("reason; run: command") into its reason and the command that fixes it. */
export function loginNotice(message: string | undefined): { reason: string; command: string } {
  const [reason, command] = (message ?? '').split(/;\s*run:\s*/);
  const text = reason.trim().replace(/[.\s]+$/, '');
  return {
    reason: text ? text.charAt(0).toUpperCase() + text.slice(1) : 'Instagram wants you to sign in again',
    command: command?.trim() || DEFAULT_LOGIN_COMMAND,
  };
}

function FilterButton({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className="px-3 py-1.5 rounded-lg text-xs font-medium transition-colors cursor-pointer"
      style={{
        background: active ? 'var(--color-accent-subtle)' : 'var(--color-bg-secondary)',
        color: active ? 'var(--color-accent)' : 'var(--color-text-secondary)',
        border: `1px solid ${active ? 'var(--color-accent)' : 'var(--color-border)'}`,
      }}
    >
      {children}
    </button>
  );
}

export function IgDigestPage() {
  const [reels, setReels] = useState<Reel[]>([]);
  const [status, setStatus] = useState<IgDigestStatus | null>(null);
  const [verdict, setVerdict] = useState<'all' | Verdict>('all');
  const [category, setCategory] = useState('');
  const [unwatchedOnly, setUnwatchedOnly] = useState(false);
  const [view, setView] = useState<View>('collection');
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Debounce typing so each keystroke does not hit the server.
  useEffect(() => {
    const t = setTimeout(() => setSearch(query), 250);
    return () => clearTimeout(t);
  }, [query]);

  const refreshStatus = useCallback(() => {
    fetchIgDigestStatus().then(setStatus).catch(() => {});
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const list = await listReels({
        verdicts: verdict === 'all' ? undefined : [verdict],
        unwatched: view === 'collection' && unwatchedOnly,
        q: search,
        category,
        removed: view === 'removed',
        limit: 500,
      });
      setReels(list);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [verdict, category, unwatchedOnly, view, search]);

  useEffect(() => {
    load();
  }, [load]);
  useEffect(() => {
    refreshStatus();
  }, [refreshStatus]);

  const replace = (updated: Reel) =>
    setReels((list) => list.map((r) => (r.id === updated.id ? updated : r)));

  const handleWatched = async (reel: Reel) => {
    try {
      const updated = await setWatched(reel.id, !reel.watched);
      if (unwatchedOnly && updated.watched) setReels((l) => l.filter((r) => r.id !== reel.id));
      else replace(updated);
      refreshStatus();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not update the reel');
    }
  };

  const handleRate = async (reel: Reel, rating: Rating) => {
    try {
      const updated = await rateReel(reel.id, rating);
      if (updated.removed_at && !reel.removed_at) {
        // Thumbs down removes the reel on the server; Undo restores it and clears the rating.
        setReels((l) => l.filter((r) => r.id !== reel.id));
        refreshStatus();
        toast(`Removed "${reel.title}"`, {
          action: { label: 'Undo', onClick: () => handleRestore(reel) },
          duration: 8000,
        });
      } else {
        replace(updated);
      }
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not save the rating');
    }
  };

  const handleRelabel = async (reel: Reel, labels: { verdict?: Verdict; category?: string }) => {
    try {
      replace(await relabelReel(reel.id, labels));
      refreshStatus();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not change the label');
    }
  };

  const handleRestore = async (reel: Reel) => {
    try {
      await restoreReel(reel.id);
      toast.success(`Restored "${reel.title}"`);
      load();
      refreshStatus();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not restore the reel');
    }
  };

  const handleRemove = async (reel: Reel) => {
    try {
      await removeReel(reel.id);
      setReels((l) => l.filter((r) => r.id !== reel.id));
      refreshStatus();
      toast(`Removed "${reel.title}"`, {
        action: { label: 'Undo', onClick: () => handleRestore(reel) },
        duration: 8000,
      });
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not remove the reel');
    }
  };

  const counts = status?.counts.verdicts;
  const countFor = (key: 'all' | Verdict) => {
    if (!counts) return null;
    const field = unwatchedOnly ? 'unwatched' : 'total';
    if (key === 'all') {
      if (!unwatchedOnly) return status?.counts.total ?? null;
      return Object.values(counts).reduce((sum, c) => sum + (c?.unwatched ?? 0), 0);
    }
    return counts[key]?.[field] ?? 0;
  };
  const categoryCounts = status?.counts.categories;
  const line = statusLine(status);
  const needsYou = status?.run.login === 'needs you';
  const notice = needsYou ? loginNotice(status?.run.message) : null;
  const paused = pauseText(status?.schedule);
  const failed = collectFailure(status);

  return (
    <div className="flex-1 overflow-y-auto px-6 py-10">
      <div className="max-w-4xl mx-auto">
        <header className="mb-6">
          <h1 className="text-lg font-semibold" style={{ color: 'var(--color-text)' }}>
            IG Digest
          </h1>
          {(line || paused) && (
            <p className="text-xs mt-1" style={{ color: 'var(--color-text-tertiary)' }}>
              {line}
              {line && paused ? ' · ' : ''}
              {paused && <span style={{ color: 'var(--color-warning)' }}>{paused}</span>}
            </p>
          )}
          {failed && (
            <p className="text-xs mt-1" style={{ color: 'var(--color-warning)' }}>
              Last collection failed: {failed}
            </p>
          )}
          {notice && (
            <p
              role="alert"
              className="text-sm mt-3 px-3 py-2 rounded-lg"
              style={{ color: 'var(--color-warning)', background: 'var(--color-accent-amber-subtle)' }}
            >
              Collection stopped: {notice.reason}. Run <code>{notice.command}</code>
              {notice.command.endsWith('--show') ? ' and finish the check in Chrome.' : '.'}
            </p>
          )}
        </header>

        <div className="flex flex-wrap items-center gap-2 mb-3">
          {FILTERS.map((f) => {
            const n = countFor(f.key);
            return (
              <FilterButton key={f.key} active={verdict === f.key} onClick={() => setVerdict(f.key)}>
                {f.label}
                {n !== null && view === 'collection' ? ` (${n})` : ''}
              </FilterButton>
            );
          })}
          <span className="mx-1 h-5 w-px" style={{ background: 'var(--color-border)' }} aria-hidden="true" />
          <FilterButton
            active={unwatchedOnly && view === 'collection'}
            onClick={() => {
              setView('collection');
              setUnwatchedOnly((v) => !v);
            }}
          >
            Unwatched only
          </FilterButton>
          <FilterButton active={view === 'removed'} onClick={() => setView(view === 'removed' ? 'collection' : 'removed')}>
            Removed{status?.counts.removed ? ` (${status.counts.removed})` : ''}
          </FilterButton>
        </div>

        <div className="flex flex-wrap items-center gap-2 mb-3" role="group" aria-label="Category">
          <FilterButton active={category === ''} onClick={() => setCategory('')}>
            All categories
          </FilterButton>
          {CATEGORIES.map((c) => {
            const n = categoryCounts?.[c]?.[unwatchedOnly ? 'unwatched' : 'total'];
            if (n === 0 && category !== c) return null;
            return (
              <FilterButton key={c} active={category === c} onClick={() => setCategory(category === c ? '' : c)}>
                {c}
                {n !== undefined && view === 'collection' ? ` (${n})` : ''}
              </FilterButton>
            );
          })}
        </div>

        <label className="relative block mb-5">
          <span className="sr-only">Search reels</span>
          <Search
            size={14}
            aria-hidden="true"
            className="absolute left-2.5 top-1/2 -translate-y-1/2"
            style={{ color: 'var(--color-text-tertiary)' }}
          />
          <Input
            type="search"
            data-page-search=""
            aria-keyshortcuts="/"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search reels"
            className="pl-8"
          />
        </label>

        {view === 'removed' && (
          <p className="text-xs mb-3" style={{ color: 'var(--color-text-tertiary)' }}>
            Deleted for good after {status?.undo_days ?? 7} days.
          </p>
        )}

        {error ? (
          <div className="hud-panel p-6 text-sm" role="alert" style={{ color: 'var(--color-error)' }}>
            Could not load reels: {error}
          </div>
        ) : loading && reels.length === 0 ? (
          <div className="flex items-center gap-2 text-sm py-10 justify-center" style={{ color: 'var(--color-text-tertiary)' }}>
            <Loader2 size={14} className="animate-spin" aria-hidden="true" />
            Loading reels
          </div>
        ) : reels.length === 0 ? (
          <div className="hud-panel p-8 text-center text-sm" style={{ color: 'var(--color-text-secondary)' }}>
            {view === 'removed'
              ? 'Nothing removed.'
              : search || verdict !== 'all' || category || unwatchedOnly
                ? 'No reels match these filters.'
                : 'No reels yet.'}
          </div>
        ) : (
          <div className="flex flex-col gap-3">
            {reels.map((r) => (
              <ReelCard
                key={r.id}
                reel={r}
                onToggleWatched={handleWatched}
                onRate={handleRate}
                onRemove={handleRemove}
                onRestore={handleRestore}
                onRelabel={handleRelabel}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

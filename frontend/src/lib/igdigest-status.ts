import type { IgDigestSchedule, IgDigestStatus } from './igdigest-api';

/** "Last updated 21 Dec, 09:42 · Next collection 24 Dec". */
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

export type CollectionNote =
  | { kind: 'sign-in'; reason: string; command: string }
  | { kind: 'failed'; reason: string };

/**
 * What to tell the user about the last collection, or null when nothing is wrong.
 * The server sets `login` to "ok" or "needs you", so only the second asks for a sign-in.
 */
export function collectionNote(status: IgDigestStatus | null): CollectionNote | null {
  if (status?.run.login === 'needs you') return { kind: 'sign-in', ...loginNotice(status.run.message) };
  const reason = collectFailure(status);
  return reason ? { kind: 'failed', reason } : null;
}

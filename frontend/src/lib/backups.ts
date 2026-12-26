import { apiFetch } from './api';
import { reminderTime } from './daily-api';

export type BackupKind = 'daily' | 'manual' | 'before-restore';

export interface Backup {
  id: string;
  /** Seconds since 1970. */
  created_at: number;
  kind: BackupKind;
  /** Bytes. */
  size: number;
  /** Ids of the parts it can put back. */
  parts: string[];
  /** Files that were damaged when it was made, so they are not in it. */
  damaged: string[];
}
export interface RestoreResult {
  ok: boolean;
  at: number;
  /** Missing when the backup could not be found any more. */
  backup_created_at?: number;
  /** Why it failed. */
  message: string;
  /** The backup made just before, which undoes the restore. */
  safety_id?: string;
  /** Settings whose keys have to be entered again. */
  keys_missing?: string[];
  /** New names of damaged files that were kept. */
  kept_files?: string[];
}
export interface Backups {
  automatic: boolean;
  /** How many daily backups are kept. */
  keep: number;
  folder: string;
  /** Why the last daily backup failed. */
  problem: { message: string; at: number } | null;
  parts: { id: string; label: string }[];
  /** Newest first. */
  backups: Backup[];
  /** The restore that happens when Jarvis next starts. */
  waiting: { backup_id: string; parts: string[] } | null;
  last_restore: RestoreResult | null;
}

const UNREACHABLE = 'Jarvis is not reachable. Check that it is running.';

async function request(path: string, init: RequestInit, failure: string): Promise<Backups> {
  let response: Response;
  try {
    response = await apiFetch('/v1/backups' + path, init);
  } catch {
    throw new Error(UNREACHABLE);
  }
  // The dashboard's own server answers for a Jarvis that is not running.
  if (response.status === 502) throw new Error(UNREACHABLE);
  const body = await response.json().catch(() => null) as (Partial<Backups> & { detail?: unknown }) | null;
  if (response.ok && Array.isArray(body?.backups)) return body as Backups;
  // A server without backups answers with the dashboard's own page, or "Not Found".
  if (response.ok || response.status === 405 || body?.detail === 'Not Found') {
    throw new Error('Restart Jarvis to use backups.');
  }
  throw new Error(typeof body?.detail === 'string' ? body.detail : failure);
}

export const fetchBackups = () => request('', {}, 'Could not load the backups. Try again.');
export const makeBackup = () => request('', { method: 'POST' }, 'Could not make a backup. Try again.');
export const deleteBackup = (id: string) =>
  request(`/${encodeURIComponent(id)}`, { method: 'DELETE' }, 'Could not delete the backup. Try again.');
/** Asks for a restore, which happens when Jarvis next starts. */
export const requestRestore = (id: string, parts: string[]) => request(`/${encodeURIComponent(id)}/restore`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ parts }),
}, 'Could not restore this backup. Try again.');
export const cancelRestore = () => request('/waiting', { method: 'DELETE' }, 'Could not cancel the restore. Try again.');

/** "640 KB" or "12.3 MB". */
export function fileSize(bytes: number): string {
  const digits = (value: number, most: number) => value.toLocaleString(undefined, { maximumFractionDigits: most });
  if (bytes < 1024 * 1024) return `${digits(Math.ceil(bytes / 1024), 0)} KB`;
  if (bytes < 1024 ** 3) return `${digits(bytes / 1024 ** 2, 1)} MB`;
  return `${digits(bytes / 1024 ** 3, 1)} GB`;
}

/** "Lists", "Lists and Memories", "Lists, Memories and Agents". Names that hold an "and" get one more comma. */
export function inWords(names: string[]): string {
  if (names.length < 2) return names.join('');
  const comma = names.some((name) => name.includes(' and ')) ? ',' : '';
  return `${names.slice(0, -1).join(', ')}${comma} and ${names[names.length - 1]}`;
}

/** The time within a sentence: "today, 07:55". */
export function timeInSentence(seconds: number, now = new Date()): string {
  return reminderTime(seconds, now).replace(/^(Today|Yesterday|Tomorrow)/, (day) => day.toLowerCase());
}

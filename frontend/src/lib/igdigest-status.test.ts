import { describe, expect, it } from 'vitest';
import { collectFailure, collectionNote, loginNotice, nextCollection, pauseText } from './igdigest-status';
import type { IgDigestSchedule, IgDigestStatus } from './igdigest-api';

describe('loginNotice', () => {
  it('uses the command named in the stop message', () => {
    expect(loginNotice('no saved login; run: jarvis igdigest login --setup')).toEqual({
      reason: 'No saved login',
      command: 'jarvis igdigest login --setup',
    });
  });

  it('falls back to the visible sign-in for security checks', () => {
    expect(loginNotice('security check at https://www.instagram.com/challenge/')).toEqual({
      reason: 'Security check at https://www.instagram.com/challenge/',
      command: 'jarvis igdigest login --show',
    });
  });

  it('copes with a missing message', () => {
    expect(loginNotice(undefined).command).toBe('jarvis igdigest login --show');
    expect(loginNotice('').reason).toBe('Instagram wants you to sign in again');
  });
});

const schedule = (over: Partial<IgDigestSchedule> = {}): IgDigestSchedule => ({
  mode: 'wait',
  next_run: '2026-11-25',
  paused: [],
  restarting: false,
  last_watched: '2026-11-21T20:00:00',
  unwatched: 4,
  max_unwatched: 15,
  idle_days: 2,
  interval_days: 3,
  ...over,
});

describe('pauseText', () => {
  it('stays empty while collection is running normally', () => {
    expect(pauseText(undefined)).toBeNull();
    expect(pauseText(schedule())).toBeNull();
  });

  it('gives the reasons in a few words', () => {
    expect(pauseText(schedule({ paused: ['idle'] }))).toBe('Paused: nothing watched since 21 Nov');
    expect(pauseText(schedule({ paused: ['idle', 'limit'], unwatched: 31 }))).toBe(
      'Paused: 31 unwatched Gold and Silver (limit 15), nothing watched since 21 Nov',
    );
    expect(pauseText(schedule({ paused: ['idle'], last_watched: null }))).toBe('Paused: nothing watched yet');
  });
});

describe('collectFailure', () => {
  const status = (run: IgDigestStatus['run']) => ({ run }) as IgDigestStatus;

  it('shows why the last collection failed, but not sign-in stops', () => {
    expect(collectFailure(status({ login: 'ok', message: 'collect failed: browser closed', pending_now: 0, running: false }))).toBe(
      'browser closed',
    );
    expect(
      collectFailure(status({ login: 'ok', message: 'collect failed: BrowserContext.close: Target closed', pending_now: 0, running: false })),
    ).toBe('Target closed');
    expect(collectFailure(status({ login: 'needs you', message: 'collect failed: x', pending_now: 0, running: false }))).toBeNull();
    expect(collectFailure(status({ login: 'ok', message: '', pending_now: 0, running: false }))).toBeNull();
    expect(collectFailure(null)).toBeNull();
  });
});

describe('collectionNote', () => {
  const status = (run: Partial<IgDigestStatus['run']>) => ({ run: { pending_now: 0, running: false, ...run } }) as IgDigestStatus;

  it('says nothing when the sign-in is fine', () => {
    expect(collectionNote(status({ login: 'ok', message: '' }))).toBeNull();
    // Before the first collection the server has neither field.
    expect(collectionNote(status({}))).toBeNull();
    expect(collectionNote(null)).toBeNull();
  });

  it('asks for a sign-in only when the server says it needs the user', () => {
    expect(collectionNote(status({ login: 'needs you', message: 'no saved login; run: jarvis igdigest login --setup' }))).toEqual({
      kind: 'sign-in',
      reason: 'No saved login',
      command: 'jarvis igdigest login --setup',
    });
    expect(collectionNote(status({ login: 'needs you' }))).toEqual({
      kind: 'sign-in',
      reason: 'Instagram wants you to sign in again',
      command: 'jarvis igdigest login --show',
    });
  });

  it('shows a failed collection while the sign-in is fine', () => {
    expect(collectionNote(status({ login: 'ok', message: 'collect failed: Page.goto: Timeout 30000ms exceeded' }))).toEqual({
      kind: 'failed',
      reason: 'Timeout 30000ms exceeded',
    });
  });
});

describe('nextCollection', () => {
  const today = new Date(2026, 10, 22, 12, 0);

  it('shows the next date, or the next daily check once due', () => {
    expect(nextCollection(schedule(), today)).toBe('Next collection 25 Nov');
    expect(nextCollection(schedule({ next_run: '2026-11-22' }), today)).toBe('Next collection at the next daily check');
    expect(nextCollection(schedule({ restarting: true, next_run: '2026-11-22' }), today)).toBe(
      'Collecting again at the next daily check',
    );
  });

  it('says nothing while paused', () => {
    expect(nextCollection(schedule({ paused: ['limit'] }), today)).toBe('');
  });
});

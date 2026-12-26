/**
 * Reminders that have come due and are not dismissed yet, newest first. They are kept
 * here rather than in her page, so they survive the page being reloaded or recreated.
 */
import { app } from 'electron';
import { readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import type { WaitingReminder } from '@shared/types';
import { SNOOZE_CHOICES, snoozedText } from '@shared/snooze';
import { summon } from './buddyWindow';
import { jarvis } from './context';
import type { DueReminder } from './jarvis/client';
import { sendMood, sendReminders } from './ui';

let waiting: WaitingReminder[] = [];
/** What Jarvis calls each of them, by the id used here. */
const known = new Map<number, DueReminder>();
let lastId = 0;

export function waitingReminders(): WaitingReminder[] {
  return waiting;
}

/** The one Jarvis is being asked to snooze; see snoozeReminder. */
let snoozing: unknown = null;

/** Shows one that has come due, leaving the keyboard with the app being used. */
export function showReminder(due: DueReminder): void {
  summon(false);
  sendMood('love');
  addReminder(due);
}

/** Adds one that has come due. It replaces an earlier time or a snoozed copy of the same one. */
export function addReminder(due: DueReminder): void {
  lastId += 1;
  for (const id of withOrigin(due.origin)) forget(id);
  known.set(lastId, due);
  waiting = [
    {
      id: lastId,
      text: due.text,
      note: due.note,
      canSnooze: due.id !== null,
      ...(due.missed && { missed: true }),
      ...(due.summary && { summary: true }),
    },
    ...waiting,
  ];
  sendReminders(waiting);
}

const handedOver = () => join(app.getPath('userData'), 'waiting-reminders.json');

/** Leaves what is still waiting to the Koi that takes this one's place. */
export function handOverReminders(): void {
  if (known.size > 0) writeFileSync(handedOver(), JSON.stringify([...known.values()]));
}

/** Takes up what the Koi before this one left. */
export function takeOverReminders(): void {
  try {
    const left = JSON.parse(readFileSync(handedOver(), 'utf8')) as DueReminder[];
    rmSync(handedOver());
    for (const due of left) addReminder(due);
  } catch {
    // Nothing was left.
  }
}

function withOrigin(origin: number | null): number[] {
  if (origin === null) return [];
  return [...known].filter(([, r]) => r.origin === origin).map(([id]) => id);
}

/** One was snoozed in Chat, by voice or on the dashboard, so it no longer waits here. */
export function snoozedElsewhere(origin: number): void {
  const gone = withOrigin(origin).filter((id) => id !== snoozing);
  if (gone.length === 0) return;
  for (const id of gone) forget(id);
  sendReminders(waiting);
}

function forget(id: unknown): void {
  waiting = waiting.filter((r) => r.id !== id);
  known.delete(id as number);
}

export function dismissReminder(id: unknown): void {
  forget(id);
  sendReminders(waiting);
}

/**
 * Has Jarvis show a reminder again later, and drops it here. Resolves to what to say about it.
 * If Jarvis cannot do it, this rejects and the reminder stays. The page that asked takes it
 * away itself, together with showing the answer, so the bubble does not go empty in between.
 */
export async function snoozeReminder(id: unknown, choice: unknown): Promise<string> {
  const reminder = known.get(id as number);
  const until = SNOOZE_CHOICES.find((c) => c.id === choice)?.until;
  if (!reminder || reminder.id === null || !until) {
    throw new Error('This reminder can no longer be snoozed.');
  }
  snoozing = id;
  try {
    const dueAt = await jarvis.snoozeReminder(
      reminder.id,
      until(new Date()).getTime(),
      reminder.text,
    );
    forget(id);
    return snoozedText(new Date(dueAt), new Date());
  } finally {
    snoozing = null;
  }
}

/**
 * "Restart Jarvis" in the tray: the server and Koi, the parts that "Quit Jarvis" closes
 * apart from the dashboard, which stays open.
 *
 * The server restarts itself, as it does for the dashboard. Koi stays open until a new Koi
 * has started and takes her place (see index.ts), so she is never gone for good.
 */
import { dialog } from 'electron';
import { summon } from './buddyWindow';
import { agent, jarvis, store } from './context';
import { JarvisOfflineError, type RestartState } from './jarvis/client';
import { isLocalAddress } from './jarvis/launch';
import { runLauncher } from './launcher';
import { offlineReply } from './startup';
import { sendMood, sendNotice } from './ui';

const CHECK_MS = 500;
/** Ollama and a new build of Koi may both have to come first. */
const REPLACED_WITHIN_MS = 3 * 60_000;

const REPLY = 'A reply is being written.';
const BACK_SOON = "Restarting. I'll be right back.";
const KEPT = "Jarvis won't restart now.";
const NOT_REPLACED = 'I could not restart myself. Close me and open Jarvis again.';

const sleep = (ms: number) => new Promise((done) => setTimeout(done, ms));

/** Between the menu and the server's answer, the question included. */
let asking = false;
/** The new Koi is on her way. */
let replacing = false;
/** Counts the restarts being followed; only the last one is. */
let followed = 0;

export async function restartJarvis(): Promise<void> {
  if (asking) return;
  summon(false);
  if (replacing) return;
  asking = true;
  try {
    await ask();
  } catch (e) {
    if (!(e instanceof JarvisOfflineError)) fail(e instanceof Error ? e.message : String(e));
    else if (isLocalAddress(store.get().jarvisUrl)) replaceKoi(false);
    else sendNotice(offlineReply());
  } finally {
    asking = false;
  }
}

async function ask(): Promise<void> {
  let state = await jarvis.restartState();
  if (state.problem) return fail(state.problem);
  // A reply from another model than Jarvis's is not known to the server.
  const busy = [...new Set([...state.busy, ...(agent.working ? [REPLY] : [])])];
  let choice: Choice = 'idle';
  if (!state.restarting && (state.waiting || busy.length > 0)) {
    choice = await question(busy);
    if (choice === 'cancel' && !state.waiting) return;
  }
  if (choice === 'cancel') state = await jarvis.cancelRestart();
  else if (!state.restarting && !(state.waiting && choice === 'idle'))
    state = await jarvis.restart(choice);
  void follow(state, choice === 'now');
}

type Choice = 'idle' | 'now' | 'cancel';

async function question(busy: string[]): Promise<Choice> {
  const { response } = await dialog.showMessageBox({
    type: 'question',
    title: 'Restart Jarvis',
    message: 'Jarvis is still working',
    detail:
      `${busy.join('\n')}\n\nRestarting now cuts this short. Jarvis can also finish it first.`.trim(),
    buttons: ['Restart when finished', 'Restart now', 'Cancel'],
    defaultId: 0,
    cancelId: 2,
    noLink: true,
  });
  return (['idle', 'now', 'cancel'] as const)[response] ?? 'cancel';
}

/** Waits until the old server has gone, and has Koi follow it. */
async function follow(state: RestartState, now: boolean): Promise<void> {
  const mine = ++followed;
  const { instance } = state;
  let told = false;
  for (;;) {
    if (!state.waiting && !state.restarting) {
      if (state.error) fail(state.error);
      else sendNotice({ text: KEPT, notice: true });
      return;
    }
    if (state.restarting) sayBackSoon();
    else if (state.busy.length > 0 && !told) {
      told = true;
      sendNotice({
        text: `Jarvis restarts when this is finished: ${state.busy.join(' ')}`,
        notice: true,
      });
    }
    await sleep(CHECK_MS);
    // One that answers too slowly, or not in full, is still there.
    const answer = await jarvis
      .restartState()
      .catch((e: unknown) => (e instanceof JarvisOfflineError ? null : state));
    if (mine !== followed) return;
    if (answer?.instance !== instance) break;
    state = answer;
  }
  while (!now && agent.working) await sleep(CHECK_MS);
  replaceKoi(true);
}

function sayBackSoon(): void {
  sendMood('working');
  sendNotice({ text: BACK_SOON, sticky: true, notice: true });
}

/** Opens the new Koi. `serverComing` is false when the launcher has to start Jarvis too. */
function replaceKoi(serverComing: boolean): void {
  if (replacing) return;
  replacing = true;
  sayBackSoon();
  const stillHere = () => {
    if (!replacing) return;
    replacing = false;
    clearTimeout(late);
    fail(NOT_REPLACED);
  };
  const late = setTimeout(stillHere, REPLACED_WITHIN_MS);
  runLauncher(
    'koi',
    { OPENJARVIS_REPLACES_KOI: '1', ...(serverComing && { OPENJARVIS_STARTING: '1' }) },
    stillHere,
  );
}

function fail(text: string): void {
  sendMood('sad');
  sendNotice({ text, error: true });
}

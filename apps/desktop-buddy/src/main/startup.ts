/**
 * The desktop launcher can start the Jarvis server together with the buddy, so
 * she appears before the server is ready. Until it answers she says so, and
 * messages wait for it.
 */
import type { ReplyEvent } from '@shared/types';
import { jarvis, store, warmJarvis } from './context';
import { isLocalAddress } from './jarvis/launch';
import { sendMood, sendNotice } from './ui';

// Set by the desktop launcher when it starts the server and the buddy together.
export const jarvisStarting = process.env['OPENJARVIS_STARTING'] === '1';
/** This Koi was opened to take the place of the one that is open; see restart.ts. */
export const replacesKoi = process.env['OPENJARVIS_REPLACES_KOI'] === '1';
// Both are about this start only, and she passes her environment on.
delete process.env['OPENJARVIS_STARTING'];
delete process.env['OPENJARVIS_REPLACES_KOI'];
// The launcher itself gives the server four minutes.
const STARTUP_WAIT_MS = 4 * 60_000;
const STARTUP_POLL_MS = 500;

export const JARVIS_READY = 'Jarvis is ready.';

/** Resolves to whether Jarvis came up; null when the buddy is not waiting for it. */
let jarvisReady: Promise<boolean> | null = null;
let startupWatched = false;
/** Messages sent while waiting; they get the answer, so no separate "ready" bubble. */
let waitingMessages = 0;

async function pollJarvis(): Promise<boolean> {
  const deadline = Date.now() + STARTUP_WAIT_MS;
  while (Date.now() < deadline) {
    if (await jarvis.isRunning()) return true;
    await new Promise((r) => setTimeout(r, STARTUP_POLL_MS));
  }
  return false;
}

/** While the launcher starts Jarvis, say so and hold messages until it answers. */
function watchJarvisStartup(): void {
  jarvisReady = (async () => {
    if (await jarvis.isRunning()) {
      void warmJarvis();
      if (replacesKoi) sendNotice({ text: JARVIS_READY });
      return true;
    }
    sendMood('thinking');
    sendNotice({
      text: "Jarvis is starting. I'll answer once it's ready.",
      sticky: true,
    });
    const ready = await pollJarvis();
    if (ready) void warmJarvis();
    if (waitingMessages === 0) {
      sendMood(ready ? 'happy' : 'sad');
      sendNotice(ready ? { text: JARVIS_READY } : offlineReply());
    }
    return ready;
  })().finally(() => {
    jarvisReady = null;
  });
}

/** Her page listens for notices by now, so the startup bubble cannot be missed. */
export function pageReady(): void {
  if (!jarvisStarting || startupWatched) return;
  startupWatched = true;
  watchJarvisStartup();
}

/**
 * A message sent while Jarvis is still starting waits for it, with her thinking meanwhile.
 * Aborting `signal` ends the wait; Jarvis goes on starting.
 */
export async function untilJarvisStarted(signal: AbortSignal): Promise<void> {
  const ready = jarvisReady;
  if (!ready) return;
  waitingMessages += 1;
  sendMood('thinking');
  try {
    const stopped = new Promise<void>((resolve) =>
      signal.addEventListener('abort', () => resolve(), { once: true }),
    );
    await Promise.race([ready, stopped]);
  } finally {
    waitingMessages -= 1;
  }
}

export function offlineReply(): ReplyEvent {
  const local = isLocalAddress(store.get().jarvisUrl);
  return {
    text: local ? "Jarvis isn't running." : `I can't reach Jarvis at ${store.get().jarvisUrl}.`,
    error: true,
    action: local ? 'start-jarvis' : undefined,
  };
}

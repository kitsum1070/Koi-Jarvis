/**
 * Starts `jarvis serve` when the buddy finds Jarvis not running. The server
 * opens in its own console window, so it keeps running (and can be closed)
 * independently of the buddy.
 */
import { spawn } from 'node:child_process';

/**
 * The command that runs Jarvis. `jarvis buddy` passes its own interpreter in
 * `OPENJARVIS_CLI` (a JSON array); otherwise `jarvis` must be on PATH.
 */
export function jarvisCommand(env: NodeJS.ProcessEnv = process.env): string[] {
  const raw = env['OPENJARVIS_CLI'];
  if (raw) {
    try {
      const parsed: unknown = JSON.parse(raw);
      if (
        Array.isArray(parsed) &&
        parsed.length > 0 &&
        parsed.every((p) => typeof p === 'string' && p !== '')
      ) {
        return parsed as string[];
      }
    } catch {
      // fall through to the default
    }
  }
  return ['jarvis'];
}

/** `serve` arguments that match the address the buddy is set to use. */
export function serveArgs(jarvisUrl: string): string[] {
  const url = new URL(jarvisUrl);
  const host = url.hostname === 'localhost' ? '127.0.0.1' : url.hostname;
  const port = url.port || (url.protocol === 'https:' ? '443' : '80');
  return ['serve', '--host', host, '--port', port];
}

export function isLocalAddress(jarvisUrl: string): boolean {
  try {
    const host = new URL(jarvisUrl).hostname;
    return host === '127.0.0.1' || host === 'localhost' || host === '::1' || host === '[::1]';
  } catch {
    return false;
  }
}

/** As long as the desktop launcher gives the server. */
const START_WAIT_MS = 4 * 60_000;

export type Spawner = typeof spawn;

/** Starts the server; resolves once it answers or rejects after `waitMs`. */
export async function startJarvis(
  jarvisUrl: string,
  isRunning: () => Promise<boolean>,
  options: { spawner?: Spawner; waitMs?: number; pollMs?: number; env?: NodeJS.ProcessEnv } = {},
): Promise<void> {
  if (!isLocalAddress(jarvisUrl)) {
    throw new Error('Jarvis is set to another computer, so it cannot be started from here.');
  }
  if (await isRunning()) return;
  const [exe, ...prefix] = jarvisCommand(options.env);
  if (!exe) throw new Error('No command to start Jarvis.');
  const spawner = options.spawner ?? spawn;
  await new Promise<void>((resolve, reject) => {
    const child = spawner(exe, [...prefix, ...serveArgs(jarvisUrl)], {
      detached: true,
      stdio: 'ignore',
      windowsHide: false,
    });
    child.once('error', (e: Error) =>
      reject(
        new Error(
          `Could not start Jarvis (${e.message}). Run "jarvis serve" in a terminal instead.`,
        ),
      ),
    );
    child.once('spawn', () => {
      child.unref();
      resolve();
    });
  });
  const deadline = Date.now() + (options.waitMs ?? START_WAIT_MS);
  const poll = options.pollMs ?? 1000;
  while (Date.now() < deadline) {
    if (await isRunning()) return;
    await new Promise((r) => setTimeout(r, poll));
  }
  throw new Error('Jarvis is taking a while to start. Try again in a moment.');
}

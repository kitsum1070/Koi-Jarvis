/** The desktop launcher, a script that opens and closes Jarvis's parts together. */
import { spawn } from 'node:child_process';

// Set by the launcher when it opens the buddy.
const launcher = process.env['OPENJARVIS_LAUNCHER']?.trim() || '';

export const hasLauncher = launcher !== '';

/** Runs the launcher with one argument; `env` is added to its environment. */
export function runLauncher(
  mode: 'dashboard' | 'koi' | 'stop',
  env: Record<string, string> = {},
  onError: (e: Error) => void = () => {},
): void {
  if (!launcher) return;
  const command = launcher.toLowerCase().endsWith('.vbs')
    ? { file: 'wscript.exe', args: [launcher, mode] }
    : { file: launcher, args: [mode] };
  const child = spawn(command.file, command.args, {
    detached: true,
    stdio: 'ignore',
    windowsHide: true,
    env: { ...process.env, ...env },
  });
  child.once('error', onError);
  child.unref();
}

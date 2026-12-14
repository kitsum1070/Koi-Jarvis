/**
 * The settings, the Jarvis client and the agent, shared by every part of the
 * main process. Nothing here touches a window.
 */
import { app } from 'electron';
import { Agent } from './agent';
import { JarvisClient } from './jarvis/client';
import { createProvider } from './providers';
import type { Provider } from './providers/types';
import { SettingsStore } from './settings';

// A separate profile folder, used by scripts/drive.cjs so test runs leave real settings alone.
const userDataOverride = process.env['BUDDY_USER_DATA'];
if (userDataOverride) app.setPath('userData', userDataOverride);

export const store = new SettingsStore();
export const jarvis = new JarvisClient({
  baseUrl: () => store.get().jarvisUrl,
  apiKey: () => store.getSecret('jarvis') ?? '',
});

let provider: Provider | null = null;
let providerKey = '';

/** Builds the provider lazily and only rebuilds when the relevant settings change. */
function currentProvider(): Provider {
  const s = store.get();
  const key = `${s.provider}|${s.models[s.provider]}|${s.ollamaUrl}`;
  if (!provider || providerKey !== key) {
    provider = createProvider(s.provider, s, (name) => store.getSecret(name), jarvis);
    providerKey = key;
  }
  return provider;
}

/** A changed API key is picked up by the next message. */
export function forgetProvider(): void {
  provider = null;
}

export const agent = new Agent(currentProvider, { jarvis });

/** Warm-ups closer together than this are skipped; Jarvis keeps the model loaded far longer. */
const WARM_GAP_MS = 60_000;
let lastWarm = 0;
let warming = false;

/**
 * Asks Jarvis to load its reply model before a message needs it, since loading
 * takes 15 seconds or more. Runs when she starts, when Jarvis comes up, after
 * the PC wakes and when the pointer rests on her or her message box.
 */
export async function warmJarvis(): Promise<void> {
  const s = store.get();
  if (s.provider !== 'jarvis' || warming || Date.now() - lastWarm < WARM_GAP_MS) return;
  warming = true;
  try {
    if ((await jarvis.isRunning()) && (await jarvis.warm(s.models.jarvis.trim()))) {
      lastWarm = Date.now();
    }
  } finally {
    warming = false;
  }
}

/** Music plays inside Jarvis; the tray asks Jarvis to stop it. */
export async function stopMusic(): Promise<boolean> {
  try {
    return (await jarvis.stopMusic()).stopped;
  } catch {
    return false;
  }
}

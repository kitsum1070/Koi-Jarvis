import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({ profile: '' }));

vi.mock('electron', () => ({
  app: { getPath: () => h.profile, setPath: (_name: string, path: string) => (h.profile = path) },
  safeStorage: {},
}));

const context = async () => {
  vi.resetModules();
  return import('./context');
};

/** Jarvis at every address, with the paths it was asked for. */
function serve(answer: (path: string) => Response) {
  const paths: string[] = [];
  vi.stubGlobal('fetch', async (url: string) => {
    const path = new URL(url).pathname;
    paths.push(path);
    return answer(path);
  });
  return paths;
}

let folder = '';

beforeEach(() => {
  vi.useFakeTimers();
  folder = mkdtempSync(join(tmpdir(), 'koi-context-'));
  h.profile = join(folder, 'real');
  vi.stubEnv('BUDDY_USER_DATA', join(folder, 'test'));
  vi.stubEnv('OPENJARVIS_URL', '');
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  rmSync(folder, { recursive: true, force: true });
});

describe('loading the model ahead of a message', () => {
  const warmUps = (paths: string[]) => paths.filter((p) => p.endsWith('/warm')).length;

  it('happens at most once a minute', async () => {
    const paths = serve(() => Response.json({ ready: true }));
    const { warmJarvis } = await context();
    await Promise.all([warmJarvis(), warmJarvis()]);
    await warmJarvis();
    expect(warmUps(paths)).toBe(1);
    vi.advanceTimersByTime(60_000);
    await warmJarvis();
    expect(warmUps(paths)).toBe(2);
  });

  it('is tried again straight away when the model was not ready', async () => {
    const paths = serve(() => Response.json({ ready: false }));
    const { warmJarvis } = await context();
    await warmJarvis();
    await warmJarvis();
    expect(warmUps(paths)).toBe(2);
  });

  it('is skipped while another model answers', async () => {
    const paths = serve(() => Response.json({ ready: true }));
    const { store, warmJarvis } = await context();
    store.update({ provider: 'ollama' });
    await warmJarvis();
    expect(paths).toEqual([]);
  });
});

describe('a test profile', () => {
  it('leaves the real settings alone', async () => {
    const { store } = await context();
    store.update({ theme: 'dark' });
    expect(existsSync(join(folder, 'test', 'settings.json'))).toBe(true);
    expect(existsSync(join(folder, 'real'))).toBe(false);
  });
});

describe('the model that answers', () => {
  it('changes with the settings, without a restart', async () => {
    const models: string[] = [];
    vi.stubGlobal('fetch', async (_url: string, init?: RequestInit) => {
      models.push((JSON.parse(String(init?.body)) as { model: string }).model);
      return Response.json({ message: { role: 'assistant', content: 'hi' } });
    });
    const { agent, store } = await context();
    store.update({ provider: 'ollama' });
    await agent.handle('one', () => {});
    store.update({ models: { ...store.get().models, ollama: 'gemma3:4b' } });
    await agent.handle('two', () => {});
    expect(models).toEqual(['qwen3:8b', 'gemma3:4b']);
  });
});

describe('stopping music from the tray', () => {
  it('reports whether any stopped, and never fails', async () => {
    serve(() => Response.json({ stopped: true }));
    const { stopMusic } = await context();
    expect(await stopMusic()).toBe(true);
    serve(() => {
      throw new TypeError('fetch failed');
    });
    expect(await stopMusic()).toBe(false);
  });
});

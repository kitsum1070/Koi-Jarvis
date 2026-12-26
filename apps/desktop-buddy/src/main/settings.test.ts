import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_SETTINGS } from '@shared/types';
import { SettingsStore } from './settings';

const os = vi.hoisted(() => ({ profile: '', encrypts: true }));

// Stands in for the Windows keychain: reversible, and refuses text it did not make.
vi.mock('electron', () => ({
  app: { getPath: () => os.profile },
  safeStorage: {
    isEncryptionAvailable: () => os.encrypts,
    encryptString: (text: string) => Buffer.from(`locked:${[...text].reverse().join('')}`),
    decryptString: (data: Buffer) => {
      const text = data.toString();
      if (!text.startsWith('locked:')) throw new Error('not made by this account');
      return [...text.slice('locked:'.length)].reverse().join('');
    },
  },
}));

const file = (name: string) => join(os.profile, name);

beforeEach(() => {
  os.profile = mkdtempSync(join(tmpdir(), 'koi-settings-'));
  os.encrypts = true;
  vi.stubEnv('OPENJARVIS_URL', '');
});

afterEach(() => {
  rmSync(os.profile, { recursive: true, force: true });
  vi.unstubAllEnvs();
});

describe('saved settings', () => {
  it('starts from the defaults and keeps changes for the next launch', () => {
    const first = new SettingsStore();
    expect(first.get()).toEqual(DEFAULT_SETTINGS);
    first.update({ theme: 'dark', musicVolume: 20 });
    expect(new SettingsStore().get()).toEqual({
      ...DEFAULT_SETTINGS,
      theme: 'dark',
      musicVolume: 20,
    });
  });

  it('changes one model without losing the others', () => {
    const store = new SettingsStore();
    store.update({ models: { ollama: 'gemma3:4b' } as never });
    expect(new SettingsStore().get().models).toEqual({
      ...DEFAULT_SETTINGS.models,
      ollama: 'gemma3:4b',
    });
  });

  it('opens with the defaults when the file is damaged', () => {
    writeFileSync(file('settings.json'), '{"theme": "da');
    expect(new SettingsStore().get()).toEqual(DEFAULT_SETTINGS);
  });

  it('hands out copies, so a caller cannot change them by accident', () => {
    const store = new SettingsStore();
    const copy = store.get();
    copy.theme = 'dark';
    copy.models.ollama = 'other';
    expect(store.get()).toEqual(DEFAULT_SETTINGS);
  });
});

describe('API keys', () => {
  it('are stored encrypted, apart from the settings, and read back', () => {
    const store = new SettingsStore();
    store.update({ theme: 'dark' });
    store.setSecret('jarvis', '  oj_sk_secret  ');
    expect(readFileSync(file('secrets.json'), 'utf8')).not.toContain('oj_sk_secret');
    expect(readFileSync(file('settings.json'), 'utf8')).not.toContain('secret');
    const reopened = new SettingsStore();
    expect(reopened.getSecret('jarvis')).toBe('oj_sk_secret');
    expect(reopened.getSecret('claude')).toBeNull();
    expect(reopened.secretStatus()).toEqual({ jarvis: true, gemini: false, claude: false });
  });

  it('are removed by saving an empty one, leaving the others', () => {
    const store = new SettingsStore();
    store.setSecret('gemini', 'g');
    store.setSecret('claude', 'c');
    store.setSecret('gemini', '   ');
    expect(store.secretStatus()).toEqual({ jarvis: false, gemini: false, claude: true });
    expect(store.getSecret('gemini')).toBeNull();
    expect(store.getSecret('claude')).toBe('c');
  });

  it('are never written when Windows cannot encrypt them', () => {
    os.encrypts = false;
    const store = new SettingsStore();
    expect(() => store.setSecret('claude', 'c')).toThrow('OS encryption is not available');
    expect(store.secretStatus().claude).toBe(false);
  });

  it('count as missing when another account encrypted them', () => {
    writeFileSync(
      file('secrets.json'),
      JSON.stringify({ jarvis: Buffer.from('someone else').toString('base64') }),
    );
    expect(new SettingsStore().getSecret('jarvis')).toBeNull();
  });
});

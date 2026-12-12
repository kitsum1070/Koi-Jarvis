/**
 * Settings live as plain JSON in the user's profile. API keys (for Jarvis
 * and the cloud fallbacks) are kept apart and encrypted with the OS keychain
 * (DPAPI on Windows), so another account on the same machine cannot read them.
 */
import { app, safeStorage } from 'electron';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import type { SecretName, SecretStatus, Settings } from '@shared/types';
import { migrateSettings } from './migrate';

function userFile(name: string): string {
  const dir = app.getPath('userData');
  mkdirSync(dir, { recursive: true });
  return join(dir, name);
}

function readJson<T>(path: string): Partial<T> {
  try {
    return JSON.parse(readFileSync(path, 'utf8')) as Partial<T>;
  } catch {
    return {};
  }
}

export class SettingsStore {
  private readonly path = userFile('settings.json');
  private readonly secretsPath = userFile('secrets.json');
  private current: Settings;

  constructor() {
    this.current = migrateSettings(readJson<Settings>(this.path), process.env);
  }

  get(): Settings {
    return { ...this.current, models: { ...this.current.models } };
  }

  update(patch: Partial<Settings>): Settings {
    this.current = {
      ...this.current,
      ...patch,
      models: { ...this.current.models, ...(patch.models ?? {}) },
    };
    writeFileSync(this.path, JSON.stringify(this.current, null, 2));
    return this.get();
  }

  private readSecrets(): Partial<Record<SecretName, string>> {
    return readJson<Record<SecretName, string>>(this.secretsPath);
  }

  setSecret(name: SecretName, value: string): void {
    const secrets = this.readSecrets();
    if (value.trim() === '') {
      delete secrets[name];
    } else {
      if (!safeStorage.isEncryptionAvailable()) throw new Error('OS encryption is not available');
      secrets[name] = safeStorage.encryptString(value.trim()).toString('base64');
    }
    writeFileSync(this.secretsPath, JSON.stringify(secrets, null, 2));
  }

  getSecret(name: SecretName): string | null {
    const stored = this.readSecrets()[name];
    if (!stored) return null;
    try {
      return safeStorage.decryptString(Buffer.from(stored, 'base64'));
    } catch {
      return null;
    }
  }

  secretStatus(): SecretStatus {
    const secrets = this.readSecrets();
    return {
      jarvis: Boolean(secrets.jarvis),
      gemini: Boolean(secrets.gemini),
      claude: Boolean(secrets.claude),
    };
  }
}

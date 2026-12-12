import { FOOT_ROOM } from '@shared/placement';
import { cleanLook } from '@shared/lyricsLook';
import { clampSpriteScale, DEFAULT_SETTINGS, SETTINGS_VERSION, type Settings } from '@shared/types';

/**
 * Brings settings saved by an older version up to date. Version 2 made Jarvis
 * the brain, so the provider switches to Jarvis once; later choices stick.
 * Version 3 saves the point under her feet rather than under her message box.
 */
export function migrateSettings(saved: Partial<Settings>, env: NodeJS.ProcessEnv): Settings {
  const current: Settings = {
    ...DEFAULT_SETTINGS,
    ...saved,
    models: { ...DEFAULT_SETTINGS.models, ...(saved.models ?? {}) },
  };
  if ((saved.settingsVersion ?? 1) < 2) current.provider = 'jarvis';
  if (!['jarvis', 'ollama', 'gemini', 'claude'].includes(current.provider)) {
    current.provider = 'jarvis';
  }
  current.spriteScale = clampSpriteScale(current.spriteScale);
  current.lyricsLook = cleanLook(saved.lyricsLook);
  const p = current.position;
  if (!p || typeof p.x !== 'number' || typeof p.y !== 'number') current.position = null;
  else if ((saved.settingsVersion ?? 1) < 3) current.position = { x: p.x, y: p.y - FOOT_ROOM };
  const sp = current.settingsPosition;
  if (!sp || typeof sp.x !== 'number' || typeof sp.y !== 'number') current.settingsPosition = null;
  // `translateTo` was briefly saved with Taiwan Chinese; `translateLanguage` replaces it.
  delete (current as Settings & { translateTo?: string }).translateTo;
  current.settingsVersion = SETTINGS_VERSION;
  // `jarvis buddy` says where it started the server; that wins over a saved default.
  const fromEnv = env['OPENJARVIS_URL']?.trim();
  if (fromEnv) current.jarvisUrl = fromEnv;
  return current;
}

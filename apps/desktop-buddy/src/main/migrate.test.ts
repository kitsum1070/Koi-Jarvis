import { describe, expect, it } from 'vitest';
import { DEFAULT_LOOK } from '@shared/lyricsLook';
import { FOOT_ROOM } from '@shared/placement';
import { DEFAULT_SETTINGS, SETTINGS_VERSION } from '@shared/types';
import { migrateSettings } from './migrate';

describe('migrateSettings', () => {
  it('keeps a saved size and spot', () => {
    const saved = { settingsVersion: SETTINGS_VERSION, spriteScale: 2, position: { x: 10, y: 80 } };
    const s = migrateSettings(saved, {});
    expect(s.spriteScale).toBe(2);
    expect(s.position).toEqual({ x: 10, y: 80 });
  });

  it('moves a spot saved under her message box to under her feet', () => {
    const s = migrateSettings({ settingsVersion: 2, position: { x: 10, y: 980 } }, {});
    expect(s.position).toEqual({ x: 10, y: 980 - FOOT_ROOM });
    expect(migrateSettings(s, {}).position).toEqual(s.position);
  });

  it('fixes sizes and spots it cannot use', () => {
    expect(migrateSettings({ spriteScale: 50 }, {}).spriteScale).toBe(8);
    expect(migrateSettings({}, {}).position).toBeNull();
    const broken = { position: { x: '1' } } as unknown as Parameters<typeof migrateSettings>[0];
    expect(migrateSettings(broken, {}).position).toBeNull();
    expect(migrateSettings({}, {}).settingsPosition).toBeNull();
    const panel = { settingsPosition: { y: 3 } } as unknown as Parameters<
      typeof migrateSettings
    >[0];
    expect(migrateSettings(panel, {}).settingsPosition).toBeNull();
    expect(migrateSettings({ settingsPosition: { x: 5, y: 6 } }, {}).settingsPosition).toEqual({
      x: 5,
      y: 6,
    });
  });

  it('keeps a saved lyrics look and repairs a broken one', () => {
    const saved = {
      lyricsLook: { design: 'bubble', size: 140, theme: 'nope' },
    } as unknown as Parameters<typeof migrateSettings>[0];
    const s = migrateSettings(saved, {});
    expect(s.lyricsLook.design).toBe('bubble');
    expect(s.lyricsLook.size).toBe(140);
    expect(s.lyricsLook.theme).toBe(DEFAULT_LOOK.theme);
    expect(migrateSettings({}, {}).lyricsLook).toEqual(DEFAULT_LOOK);
  });

  it('starts new installs at the default size', () => {
    expect(migrateSettings({}, {}).spriteScale).toBe(DEFAULT_SETTINGS.spriteScale);
  });
});

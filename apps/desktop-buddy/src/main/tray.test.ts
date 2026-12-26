import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MenuItemConstructorOptions } from 'electron';

const electron = vi.hoisted(() => ({
  register: vi.fn<(key: string) => boolean>(),
  menus: [] as unknown[],
  setToolTip: vi.fn(),
}));

vi.mock('electron', () => ({
  app: { getAppPath: () => '', quit: vi.fn() },
  globalShortcut: { register: electron.register },
  Menu: {
    buildFromTemplate: (items: unknown) => {
      electron.menus.push(items);
      return { popup: vi.fn() };
    },
  },
  nativeImage: { createFromPath: () => ({ isEmpty: () => false }) },
  Tray: class {
    setToolTip = electron.setToolTip;
    setContextMenu = vi.fn();
    on = vi.fn();
  },
}));
vi.mock('./buddyWindow', () => ({}));
vi.mock('./context', () => ({}));
vi.mock('./restart', () => ({ restartJarvis: vi.fn() }));
vi.mock('./music', () => ({
  musicForMenu: async () => null,
  musicMenu: () => ({ label: 'Music' }),
}));
vi.mock('./settingsWindow', () => ({}));
vi.mock('./ui', () => ({ scale: () => 4, ui: { win: null } }));
vi.mock('./lyrics', () => ({
  currentLyrics: () => ({ show: true, connection: 'live', track: null }),
  lyricsMenu: () => [],
}));

/** The labels of the menu built last. */
function labels(): (string | undefined)[] {
  const items = electron.menus.at(-1) as MenuItemConstructorOptions[];
  return items.filter((i) => i.type !== 'separator').map((i) => i.label);
}

beforeEach(() => {
  vi.resetModules();
  vi.stubEnv('OPENJARVIS_LAUNCHER', '');
  electron.menus.length = 0;
  electron.setToolTip.mockClear();
  electron.register.mockReset();
});

describe('names in the menus', () => {
  it('calls her Koi and gives the shortcut that brings her back', async () => {
    electron.register.mockReturnValue(true);
    const tray = await import('./tray');
    tray.registerSummonKey();

    tray.createTray();
    expect(electron.setToolTip).toHaveBeenCalledWith('Koi (Win+Alt+J shows her)');
    expect(labels()).toEqual([
      'Show Koi (Win+Alt+J)',
      'Hide',
      'Move to corner',
      'Stop music',
      'Show lyrics',
      'Forget conversation',
      'Close Koi',
    ]);

    await tray.popupBuddyMenu();
    expect(labels()).toEqual([
      'Size',
      'Move to corner',
      'Music',
      'Lyrics',
      'Wrong lyrics',
      'Settings',
      'Hide Koi and lyrics (Win+Alt+J brings her back)',
      'Close Koi',
    ]);
  });

  it('adds what the desktop launcher can do', async () => {
    vi.stubEnv('OPENJARVIS_LAUNCHER', 'launcher.vbs');
    const tray = await import('./tray');
    tray.createTray();
    expect(labels()[0]).toBe('Open dashboard');
    expect(labels().slice(-3)).toEqual(['Close Koi', 'Restart Jarvis', 'Quit Jarvis']);
  });

  it('leaves the shortcut out when none could be registered', async () => {
    electron.register.mockReturnValue(false);
    const tray = await import('./tray');
    tray.registerSummonKey();

    tray.createTray();
    expect(electron.setToolTip).toHaveBeenCalledWith('Koi');
    expect(labels()).toContain('Show Koi');

    await tray.popupBuddyMenu();
    expect(labels()).toContain('Hide Koi and lyrics');
  });
});

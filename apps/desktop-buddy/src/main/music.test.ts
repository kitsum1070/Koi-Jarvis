import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MenuItemConstructorOptions } from 'electron';
import type { MusicStatus } from '@shared/music';

const h = vi.hoisted(() => ({
  jarvis: {
    musicStatus: vi.fn(),
    playMusic: vi.fn(async () => {}),
    pauseMusic: vi.fn(async () => {}),
    resumeMusic: vi.fn(async () => {}),
    nextMusic: vi.fn(async () => {}),
    previousMusic: vi.fn(async () => {}),
    shuffleMusic: vi.fn(async () => {}),
    youtubeSignIn: vi.fn(),
    youtubeAccount: vi.fn(),
  },
  notice: vi.fn(),
  openExternal: vi.fn(async () => {}),
}));
vi.mock('electron', () => ({ shell: { openExternal: h.openExternal } }));
vi.mock('./context', () => ({ jarvis: h.jarvis }));
vi.mock('./ui', () => ({ sendNotice: h.notice }));

const { musicError, musicForMenu, musicMenu, openYouTubeSignIn, openYouTubeSwitch } =
  await import('./music');
const { JarvisError } = await import('./jarvis/client');

const status: MusicStatus = {
  state: 'playing',
  title: 'Rock & roll',
  query: 'rock',
  page: 'https://y/1',
  canSkip: true,
  finding: '',
  artist: '',
  cover: '',
  duration: 200,
  position: 0,
  live: false,
  shuffle: true,
  playlist: null,
  preview: '',
  previewLeft: null,
  volume: 30,
  defaultQuery: 'lofi',
  saved: [
    { name: 'Lofi', query: 'lofi' },
    { name: 'Rock', query: 'rock' },
  ],
};

const items = (m: MusicStatus) =>
  (musicMenu(m).submenu as MenuItemConstructorOptions[]).filter((i) => i.type !== 'separator');
const press = (item: MenuItemConstructorOptions | undefined) =>
  (item?.click as unknown as () => void)();

beforeEach(() => vi.clearAllMocks());

describe('signing in to YouTube', () => {
  it('opens the page of Google and nothing else', async () => {
    const page = 'https://accounts.google.com/o/oauth2/v2/auth?x=1';
    h.jarvis.youtubeSignIn.mockResolvedValueOnce(page);
    await openYouTubeSignIn();
    for (const other of ['https://accounts.google.com.example.com/', 'file:///C:/x']) {
      h.jarvis.youtubeSignIn.mockResolvedValueOnce(other);
      await expect(openYouTubeSignIn()).rejects.toThrow('not the sign-in page');
    }
    expect(h.openExternal.mock.calls).toEqual([[page]]);
  });

  it("opens the switch of the user's own project", async () => {
    const page = 'https://console.cloud.google.com/apis/library/youtube.googleapis.com';
    h.jarvis.youtubeAccount.mockResolvedValueOnce({ project: '123' });
    await openYouTubeSwitch();
    h.jarvis.youtubeAccount.mockResolvedValueOnce({ project: 'x&y' });
    await openYouTubeSwitch();
    expect(h.openExternal.mock.calls).toEqual([[`${page}?project=123`], [page]]);
  });
});

describe('the music in her menu', () => {
  it('controls the track and lists the saved music, with the one playing ticked', () => {
    expect(items(status).map((i) => [i.label, i.checked])).toEqual([
      ['Pause Rock && roll', undefined],
      ['Next', undefined],
      ['Lofi', false],
      ['Rock', true],
    ]);
    press(items(status)[2]);
    expect(h.jarvis.playMusic).toHaveBeenCalledWith({ query: 'lofi' });
  });

  it('goes back and shuffles in a playlist', () => {
    const playlist = { name: 'Rainy evening', link: 'https://y/list', number: 2, count: 9 };
    const menu = items({ ...status, playlist });
    expect(menu.slice(1, 4).map((i) => [i.label, i.checked])).toEqual([
      ['Next', undefined],
      ['Previous', undefined],
      ['Shuffle', true],
    ]);
    press(menu[2]);
    press(menu[3]);
    expect(h.jarvis.previousMusic).toHaveBeenCalledOnce();
    expect(h.jarvis.shuffleMusic).toHaveBeenCalledWith(false);
  });

  it('offers the last track again, and only the list before the first', () => {
    expect(items({ ...status, state: 'stopped' })[0]?.label).toBe('Play again: Rock && roll');
    expect(items({ ...status, state: 'paused' })[0]?.label).toBe('Carry on with Rock && roll');
    expect(items({ ...status, state: 'stopped', title: null })).toHaveLength(2);
  });

  it('shortens a long Chinese name between characters', () => {
    const name = '陳奕迅精選'.repeat(20);
    const label = items({ ...status, saved: [{ name, query: 'x' }] }).at(-1)?.label ?? '';
    expect([...label]).toHaveLength(49);
    expect(label.endsWith('…')).toBe(true);
  });

  it('says in her bubble when it could not play', async () => {
    h.jarvis.pauseMusic.mockRejectedValueOnce(new Error('Could not reach YouTube.'));
    press(items(status)[0]);
    await vi.waitFor(() =>
      expect(h.notice).toHaveBeenCalledWith({ text: 'Could not reach YouTube.', error: true }),
    );
  });

  it('is greyed out when Jarvis is away or older than this app', async () => {
    h.jarvis.musicStatus.mockRejectedValueOnce(new Error('offline'));
    expect(await musicForMenu()).toBeNull();
    h.jarvis.musicStatus.mockResolvedValueOnce({ playing: false, volume: 3 });
    expect(await musicForMenu()).toBeNull();
    expect(musicMenu(null).enabled).toBe(false);
    expect(musicError(new JarvisError('Not Found', 404)).message).toMatch('Restart Jarvis');
  });
});

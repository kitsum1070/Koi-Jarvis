/** Background music from her right-click menu: carry on, skip, or play something saved. */
import { shell, type MenuItemConstructorOptions } from 'electron';
import { savedNow, type MusicStatus } from '@shared/music';
import { jarvis } from './context';
import { JarvisError } from './jarvis/client';
import { sendNotice } from './ui';

/** Her menu opens without the music part when Jarvis takes longer than this to answer. */
const MENU_WAIT_MS = 400;
const NAME_LENGTH = 48;

/** For a page: problems worth reading, and a hint when Jarvis is older than this app. */
export function musicError(e: unknown): Error {
  if (e instanceof JarvisError && (e.status === 404 || e.status === 405)) {
    return new Error('Restart Jarvis to use this.');
  }
  return e instanceof Error ? e : new Error(String(e));
}

/** Opens Google's own page in the browser, and no other site's. */
export async function openYouTubeSignIn(): Promise<void> {
  const url = await jarvis.youtubeSignIn();
  if (!url.startsWith('https://accounts.google.com/')) {
    throw new Error('That is not the sign-in page of Google.');
  }
  await shell.openExternal(url);
}

/** Opens the page where the user's Google project gets access to YouTube. */
export async function openYouTubeSwitch(): Promise<void> {
  const { project } = await jarvis.youtubeAccount();
  const page = 'https://console.cloud.google.com/apis/library/youtube.googleapis.com';
  await shell.openExternal(/^\d+$/.test(project) ? `${page}?project=${project}` : page);
}

/** The music as it is now, or null when Jarvis is away, slow or too old to say. */
export async function musicForMenu(): Promise<MusicStatus | null> {
  const late = new Promise<null>((resolve) => setTimeout(() => resolve(null), MENU_WAIT_MS));
  const now = await Promise.race([jarvis.musicStatus().catch(() => null), late]);
  return Array.isArray(now?.saved) ? now : null;
}

/** An ampersand in a menu would underline the letter after it. */
function label(name: string): string {
  const letters = [...name];
  const short =
    letters.length > NAME_LENGTH ? `${letters.slice(0, NAME_LENGTH).join('').trimEnd()}…` : name;
  return short.replaceAll('&', '&&');
}

/** Finding a track takes a few seconds, so a failure is said in her bubble. */
function run(action: () => Promise<unknown>): () => void {
  return () =>
    void action().catch((e: unknown) => sendNotice({ text: musicError(e).message, error: true }));
}

export function musicMenu(m: MusicStatus | null): MenuItemConstructorOptions {
  if (!m) return { label: 'Music', enabled: false };
  const now = savedNow(m);
  const playing = m.state === 'playing';
  const title = m.title ? label(m.title) : '';
  const current: MenuItemConstructorOptions[] = title
    ? [
        playing
          ? { label: `Pause ${title}`, click: run(() => jarvis.pauseMusic()) }
          : {
              label: `${m.state === 'paused' ? 'Carry on with' : 'Play again:'} ${title}`,
              click: run(() => jarvis.resumeMusic()),
            },
        { label: 'Next', enabled: m.canSkip, click: run(() => jarvis.nextMusic()) },
        ...(m.playlist
          ? [
              { label: 'Previous', click: run(() => jarvis.previousMusic()) },
              {
                label: 'Shuffle',
                type: 'checkbox' as const,
                checked: m.shuffle,
                click: run(() => jarvis.shuffleMusic(!m.shuffle)),
              },
            ]
          : []),
        { type: 'separator' },
      ]
    : [];
  return {
    label: 'Music',
    submenu: [
      ...current,
      ...m.saved.map((s): MenuItemConstructorOptions => ({
        label: label(s.name),
        type: 'checkbox',
        checked: s === now,
        click: run(() => jarvis.playMusic({ query: s.query })),
      })),
    ],
  };
}

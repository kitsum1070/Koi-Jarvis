import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_SETTINGS, MAX_SPRITE_SCALE, type Settings } from '@shared/types';
import { DEFAULT_LOOK } from '@shared/lyricsLook';
import { JarvisCutOffError, JarvisError, JarvisOfflineError } from './jarvis/client';

const h = vi.hoisted(() => ({
  handlers: new Map<string, (e: unknown, ...args: never[]) => unknown>(),
  openExternal: vi.fn(async () => {}),
  settings: {} as Record<string, unknown>,
  reply:
    vi.fn<
      (
        text: string,
        onMood: (mood: string) => void,
        signal: AbortSignal,
        onText: (soFar: string) => void,
      ) => Promise<string>
    >(),
  replyText: vi.fn(),
  waitingReminders: vi.fn(),
  dismissReminder: vi.fn(),
  snoozeReminder: vi.fn(),
  jarvis: {
    isRunning: vi.fn(async () => true),
    translateLookup: vi.fn(),
    translateText: vi.fn(),
    updateLyricsSettings: vi.fn(async (patch: unknown) => patch),
    lyricsSettings: vi.fn(),
    listModels: vi.fn(async () => ['qwen3:8b']),
  },
  setSecret: vi.fn(),
  forgetProvider: vi.fn(),
  layout: vi.fn(),
  lyrics: {
    lyricsError: vi.fn((e: Error) => `lyrics: ${e.message}`),
    nudgeFromPage: vi.fn(),
    previewLyrics: vi.fn(),
    previewState: vi.fn(),
    reconnectLyrics: vi.fn(),
    resyncLyrics: vi.fn(),
    shownLyrics: vi.fn(() => 'the song so far'),
    songCover: vi.fn(),
    songDetails: vi.fn(),
    startLyrics: vi.fn(),
    stopPreview: vi.fn(),
  },
  syncLyricsWindow: vi.fn(),
  untilStarted: vi.fn(async () => {}),
  mood: vi.fn(),
  broadcast: vi.fn(),
  ui: { hiddenByUser: false },
}));

vi.mock('electron', () => {
  const register = (channel: string, fn: never) => void h.handlers.set(channel, fn);
  return {
    app: { quit: vi.fn() },
    BrowserWindow: { fromWebContents: vi.fn() },
    ipcMain: { handle: register, on: register },
    shell: { openExternal: h.openExternal },
  };
});
vi.mock('./context', () => ({
  agent: { handle: h.reply },
  forgetProvider: h.forgetProvider,
  jarvis: h.jarvis,
  stopMusic: vi.fn(),
  warmJarvis: vi.fn(async () => {}),
  store: {
    get: () => h.settings,
    update: (patch: object) => (h.settings = { ...h.settings, ...patch }),
    getSecret: () => null,
    setSecret: h.setSecret,
    secretStatus: () => ({ jarvis: true, gemini: false, claude: false }),
  },
}));
vi.mock('./buddyWindow', () => ({
  dragWindow: vi.fn(),
  feetNow: vi.fn(),
  hideBuddy: vi.fn(),
  layout: h.layout,
  nudgeScale: vi.fn(),
}));
vi.mock('./lyrics', () => h.lyrics);
vi.mock('./lyricsWindow', () => ({ syncLyricsWindow: h.syncLyricsWindow }));
vi.mock('./reminders', () => ({
  dismissReminder: h.dismissReminder,
  snoozeReminder: h.snoozeReminder,
  waitingReminders: h.waitingReminders,
}));
vi.mock('./settingsWindow', () => ({
  closeSettings: vi.fn(),
  isSettingsOpen: vi.fn(),
  showSettings: vi.fn(),
  toggleSettings: vi.fn(),
}));
vi.mock('./startup', () => ({
  JARVIS_READY: 'Jarvis is ready.',
  offlineReply: () => ({ text: 'offline', error: true, action: 'start-jarvis' }),
  pageReady: vi.fn(),
  untilJarvisStarted: h.untilStarted,
}));
vi.mock('./tray', () => ({ popupBuddyMenu: vi.fn(), summonLabel: vi.fn() }));
vi.mock('./ui', () => ({
  broadcastSettings: h.broadcast,
  scale: () => h.settings['spriteScale'],
  sendMood: h.mood,
  sendReplyText: h.replyText,
  ui: h.ui,
}));

const { registerIpc } = await import('./ipc');
registerIpc();

/** What a page gets back when it asks for `channel`. */
async function ask(channel: string, ...args: unknown[]): Promise<unknown> {
  const fn = h.handlers.get(channel);
  if (!fn) throw new Error(`Nothing listens on ${channel}`);
  return fn({}, ...(args as never[]));
}

const offline = () => new JarvisOfflineError('http://127.0.0.1:8000');

beforeEach(() => {
  vi.clearAllMocks();
  h.settings = { ...DEFAULT_SETTINGS };
  h.ui.hiddenByUser = false;
});

describe('sending a message', () => {
  it('waits for Jarvis to start, then answers happily', async () => {
    const order: string[] = [];
    h.untilStarted.mockImplementationOnce(async () => void order.push('started'));
    h.reply.mockImplementationOnce(async (text) => {
      order.push(text);
      return 'Hello!';
    });
    expect(await ask('buddy:send', 'hi')).toEqual({ text: 'Hello!' });
    expect(order).toEqual(['started', 'hi']);
    expect(h.mood).toHaveBeenLastCalledWith('happy');
  });

  it('offers to start Jarvis when it is not running, and passes other errors on', async () => {
    h.reply.mockRejectedValueOnce(offline());
    expect(await ask('buddy:send', 'hi')).toMatchObject({ action: 'start-jarvis' });
    h.reply.mockRejectedValueOnce(new Error('No Gemini API key saved.'));
    expect(await ask('buddy:send', 'hi')).toEqual({
      text: 'No Gemini API key saved.',
      error: true,
      mayHaveActed: false,
    });
    expect(h.mood).toHaveBeenLastCalledWith('sad');
  });

  it('warns that a failed message may have done something once a tool ran or Jarvis had it', async () => {
    h.reply.mockImplementationOnce(async (_text, onMood) => {
      onMood('working');
      throw new Error('Sorry, an error occurred: out of memory');
    });
    expect(await ask('buddy:send', 'add milk')).toMatchObject({ error: true, mayHaveActed: true });
    h.reply.mockRejectedValueOnce(new JarvisCutOffError('Jarvis took too long to answer.'));
    expect(await ask('buddy:send', 'add milk')).toMatchObject({ error: true, mayHaveActed: true });
  });
});

describe('stopping a reply', () => {
  it('ends it without an error, and says when a tool had started', async () => {
    const untilStopped = (signal: AbortSignal) =>
      new Promise<never>((_resolve, reject) =>
        signal.addEventListener('abort', () => reject(new Error('aborted'))),
      );
    h.reply.mockImplementationOnce(async (_text, onMood, signal) => {
      onMood('working');
      return untilStopped(signal);
    });
    const answer = ask('buddy:send', 'play jazz');
    await vi.waitFor(() => expect(h.mood).toHaveBeenCalledWith('working'));
    await ask('buddy:stop');
    expect(await answer).toEqual({
      text: 'Stopped.',
      stopped: true,
      notice: true,
      mayHaveActed: true,
    });
    expect(h.mood).toHaveBeenLastCalledWith('idle');
  });

  it('keeps what was written by then, unless Jarvis took it back', async () => {
    const stoppedAfter = async (...soFar: string[]) => {
      h.reply.mockImplementationOnce(async (_text, _onMood, signal, onText) => {
        soFar.forEach(onText);
        await ask('buddy:stop');
        return Promise.reject(signal.reason as Error);
      });
      return ask('buddy:send', 'tell me a story');
    };
    expect(await stoppedAfter('Once', 'Once upon a ')).toEqual({
      text: 'Once upon a',
      stopped: true,
      mayHaveActed: false,
    });
    expect(h.replyText.mock.calls).toEqual([['Once'], ['Once upon a ']]);
    expect(await stoppedAfter('I have added', '')).toMatchObject({ text: 'Stopped.' });
  });

  it('does not send a message stopped while Jarvis was still starting', async () => {
    h.untilStarted.mockImplementationOnce(async () => void (await ask('buddy:stop')));
    expect(await ask('buddy:send', 'hi')).toEqual({
      text: 'Stopped. Jarvis is still starting.',
      stopped: true,
      notice: true,
      mayHaveActed: false,
    });
    expect(h.reply).not.toHaveBeenCalled();
  });

  it('does nothing with no reply on its way, also to the next one', async () => {
    await ask('buddy:stop');
    h.reply.mockResolvedValueOnce('Hello!');
    expect(await ask('buddy:send', 'hi')).toEqual({ text: 'Hello!' });
  });
});

describe('reminders', () => {
  it('snoozes one, and says to start Jarvis when it is not there', async () => {
    h.snoozeReminder.mockResolvedValueOnce('Snoozed until 16:40.');
    expect(await ask('reminders:snooze', 1, '10m')).toBe('Snoozed until 16:40.');
    expect(h.snoozeReminder).toHaveBeenCalledWith(1, '10m');
    h.snoozeReminder.mockRejectedValueOnce(offline());
    await expect(ask('reminders:snooze', 1, '10m')).rejects.toThrow('Start Jarvis to snooze this.');
    h.snoozeReminder.mockRejectedValueOnce(new Error('Reminder not found.'));
    await expect(ask('reminders:snooze', 1, '10m')).rejects.toThrow('Reminder not found.');
  });

  it('gives a new page the ones still waiting, and takes them away when dismissed', async () => {
    const waiting = [{ id: 1, text: 'Take the bins out', note: 'Due 16:30' }];
    h.waitingReminders.mockReturnValueOnce(waiting);
    expect(await ask('reminders:get')).toEqual(waiting);
    await ask('reminders:dismiss', 1);
    expect(h.dismissReminder).toHaveBeenCalledWith(1);
  });
});

describe('the Reminders page', () => {
  it('opens in the browser at the address of Jarvis', async () => {
    h.settings['jarvisUrl'] = 'http://127.0.0.1:8000/';
    await ask('reminders:open-page');
    h.settings['jarvisUrl'] = 'file:///C:/somewhere';
    await ask('reminders:open-page');
    expect(h.openExternal.mock.calls).toEqual([['http://127.0.0.1:8000/reminders']]);
  });
});

describe('starting Jarvis from the bubble', () => {
  it('says it is ready when it already runs, and why not for another PC', async () => {
    expect(await ask('jarvis:start')).toEqual({ text: 'Jarvis is ready.' });
    h.settings['jarvisUrl'] = 'http://192.168.1.5:8000';
    expect(await ask('jarvis:start')).toMatchObject({
      error: true,
      text: expect.stringContaining('another computer'),
    });
  });
});

describe('changing settings', () => {
  it('keeps the size within its limits and lays her out again only when it changed', async () => {
    const next = (await ask('settings:update', { spriteScale: 99 })) as Settings;
    expect(next.spriteScale).toBe(MAX_SPRITE_SCALE);
    expect(h.layout).toHaveBeenCalledOnce();
    await ask('settings:update', { theme: 'dark' });
    expect(h.layout).toHaveBeenCalledOnce();
    expect(h.broadcast).toHaveBeenCalledTimes(2);
  });

  it('replaces a lyrics look it cannot read and moves the lyrics window', async () => {
    const next = (await ask('settings:update', { lyricsLook: 'nonsense' })) as Settings;
    expect(next.lyricsLook).toEqual(DEFAULT_LOOK);
    expect(h.syncLyricsWindow).toHaveBeenCalledOnce();
  });

  it('follows a new Jarvis address, unless she is hidden', async () => {
    h.ui.hiddenByUser = true;
    await ask('settings:update', { jarvisUrl: 'http://localhost:9000' });
    expect(h.lyrics.startLyrics).not.toHaveBeenCalled();
    h.ui.hiddenByUser = false;
    await ask('settings:update', { jarvisUrl: 'http://localhost:8000' });
    expect(h.lyrics.startLyrics).toHaveBeenCalledOnce();
  });

  it('uses a new key at once, without ever handing keys to the page', async () => {
    expect(await ask('secrets:set', 'gemini', 'g')).toEqual({
      jarvis: true,
      gemini: false,
      claude: false,
    });
    expect(h.setSecret).toHaveBeenCalledWith('gemini', 'g');
    expect(h.forgetProvider).toHaveBeenCalledOnce();
    expect(h.lyrics.reconnectLyrics).not.toHaveBeenCalled();
    await ask('secrets:set', 'jarvis', 'k');
    expect(h.lyrics.reconnectLyrics).toHaveBeenCalledOnce();
  });

  it('lists the models of Jarvis, and asks for a key where one is needed', async () => {
    expect(await ask('models:list', 'jarvis')).toEqual(['qwen3:8b']);
    await expect(ask('models:list', 'claude')).rejects.toThrow('No Claude API key saved');
  });
});

describe('translating', () => {
  it('uses the chosen language and explains what to do when it cannot', async () => {
    h.settings['translateLanguage'] = 'ja';
    h.jarvis.translateLookup.mockResolvedValueOnce({ translation: 'neko' });
    expect(await ask('translate:lookup', 'cat')).toEqual({ translation: 'neko' });
    expect(h.jarvis.translateLookup).toHaveBeenCalledWith('cat', 'ja');
    for (const [error, message] of [
      [offline(), 'Start Jarvis to translate.'],
      [
        new JarvisError('Jarvis answered with status 404.', 404),
        'Restart Jarvis to turn on translation.',
      ],
      [new JarvisError('Google did not answer.', 502), 'Google did not answer.'],
    ] as const) {
      h.jarvis.translateText.mockRejectedValueOnce(error);
      await expect(ask('translate:text', 'cat')).rejects.toThrow(message);
    }
  });
});

describe('lyrics', () => {
  it('opens music links in the browser and nothing else', async () => {
    await ask('lyrics:open', 'https://music.youtube.com/watch?v=x');
    for (const bad of ['https://example.com/', 'file:///C:/Windows/notepad.exe', 7, undefined]) {
      await ask('lyrics:open', bad);
    }
    expect(h.openExternal.mock.calls).toEqual([['https://music.youtube.com/watch?v=x']]);
  });

  it('asks for a fresh snapshot when a new page wants the song', async () => {
    expect(await ask('lyrics:get')).toBe('the song so far');
    expect(h.lyrics.resyncLyrics).toHaveBeenCalledOnce();
  });

  it('starts the sample song unless told to stop it', async () => {
    await ask('lyrics:preview', true);
    expect(h.lyrics.previewLyrics).toHaveBeenCalledOnce();
    await ask('lyrics:preview', false);
    expect(h.lyrics.stopPreview).toHaveBeenCalledOnce();
  });

  it('sends Jarvis only the settings it knows, within their limits', async () => {
    expect(
      await ask('lyrics:update-settings', {
        show: true,
        online: 'yes',
        hide_fullscreen: false,
        chinese: 'traditional',
        global_offset_ms: 5000.4,
        extra: 1,
      }),
    ).toEqual({
      show: true,
      hide_fullscreen: false,
      chinese: 'traditional',
      global_offset_ms: 1000,
    });
    expect(
      await ask('lyrics:update-settings', { chinese: 'klingon', global_offset_ms: NaN }),
    ).toEqual({});
  });

  it('says to start Jarvis when the settings cannot be reached', async () => {
    h.jarvis.lyricsSettings.mockRejectedValueOnce(offline());
    await expect(ask('lyrics:settings')).rejects.toThrow('Start Jarvis to change lyrics settings.');
    h.jarvis.lyricsSettings.mockRejectedValueOnce(new Error('odd'));
    await expect(ask('lyrics:settings')).rejects.toThrow('lyrics: odd');
  });
});

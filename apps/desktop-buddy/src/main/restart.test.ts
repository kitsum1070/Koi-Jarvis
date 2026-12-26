import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RestartState } from './jarvis/client';

const h = vi.hoisted(() => ({
  url: 'http://127.0.0.1:8000',
  agent: { working: false },
  jarvis: {
    restartState: vi.fn<() => Promise<unknown>>(),
    restart: vi.fn<(when: string) => Promise<unknown>>(),
    cancelRestart: vi.fn<() => Promise<unknown>>(),
  },
  summon: vi.fn(),
  notice: vi.fn(),
  launch: vi.fn(),
  question: vi.fn(),
}));

vi.mock('electron', () => ({ dialog: { showMessageBox: h.question } }));
vi.mock('./buddyWindow', () => ({ summon: h.summon }));
vi.mock('./context', () => ({
  agent: h.agent,
  jarvis: h.jarvis,
  store: { get: () => ({ jarvisUrl: h.url }) },
}));
vi.mock('./launcher', () => ({ runLauncher: h.launch }));
vi.mock('./startup', () => ({ offlineReply: () => ({ text: 'offline', error: true }) }));
vi.mock('./ui', () => ({ sendMood: vi.fn(), sendNotice: h.notice }));

const state = (more: Partial<RestartState> = {}): RestartState => ({
  instance: 'first',
  problem: '',
  busy: [],
  waiting: false,
  restarting: false,
  error: '',
  ...more,
});
const REPLY = 'A reply is being written.';
const offline = () => new client.JarvisOfflineError(h.url);
const lastNotice = () => (h.notice.mock.lastCall?.[0] as { text: string } | undefined)?.text;
const launchedWith = () => h.launch.mock.calls.map(([mode, env]) => [mode, env as object]);
const SERVER_COMING = { OPENJARVIS_REPLACES_KOI: '1', OPENJARVIS_STARTING: '1' };

let client: typeof import('./jarvis/client');
let restartJarvis: () => Promise<void>;

beforeEach(async () => {
  vi.useFakeTimers();
  vi.resetAllMocks();
  vi.resetModules();
  h.url = 'http://127.0.0.1:8000';
  h.agent.working = false;
  client = await import('./jarvis/client');
  ({ restartJarvis } = await import('./restart'));
});
afterEach(() => vi.useRealTimers());

describe('Restart Jarvis', () => {
  it('restarts the server, and opens a new Koi once the old server has gone', async () => {
    h.jarvis.restartState.mockResolvedValue(state());
    h.jarvis.restart.mockResolvedValue(state({ waiting: true }));
    await restartJarvis();
    expect(h.jarvis.restart).toHaveBeenCalledWith('idle');
    expect(h.question).not.toHaveBeenCalled();
    h.jarvis.restartState.mockResolvedValue(state({ restarting: true }));
    await vi.advanceTimersByTimeAsync(2000);
    expect(h.launch).not.toHaveBeenCalled();
    h.jarvis.restartState.mockRejectedValue(offline());
    await vi.advanceTimersByTimeAsync(500);
    expect(launchedWith()).toEqual([['koi', SERVER_COMING]]);
    expect(lastNotice()).toBe("Restarting. I'll be right back.");
    // A second click while the new Koi is on her way changes nothing.
    await restartJarvis();
    expect(h.launch).toHaveBeenCalledOnce();
  });

  it('has the launcher start a Jarvis that is not running', async () => {
    h.jarvis.restartState.mockRejectedValue(offline());
    await restartJarvis();
    expect(launchedWith()).toEqual([['koi', { OPENJARVIS_REPLACES_KOI: '1' }]]);
  });

  it('cannot start one on another computer', async () => {
    h.url = 'http://192.168.1.5:8000';
    h.jarvis.restartState.mockRejectedValue(offline());
    await restartJarvis();
    expect(h.launch).not.toHaveBeenCalled();
    expect(lastNotice()).toBe('offline');
  });

  it('stays open and says why when the server refuses', async () => {
    h.jarvis.restartState.mockResolvedValue(state());
    h.jarvis.restart.mockRejectedValue(new client.JarvisError('config.toml has a mistake.', 409));
    await restartJarvis();
    await vi.advanceTimersByTimeAsync(5000);
    expect(h.notice.mock.calls).toEqual([[{ text: 'config.toml has a mistake.', error: true }]]);
    expect(h.launch).not.toHaveBeenCalled();
  });

  it('stays open when the restart fails after waiting', async () => {
    h.jarvis.restartState.mockResolvedValue(state());
    h.jarvis.restart.mockResolvedValue(state({ waiting: true }));
    await restartJarvis();
    h.jarvis.restartState.mockResolvedValue(state({ error: 'Jarvis could not restart.' }));
    await vi.advanceTimersByTimeAsync(1000);
    expect(lastNotice()).toBe('Jarvis could not restart.');
    expect(h.launch).not.toHaveBeenCalled();
  });

  it('says so when no new Koi came', async () => {
    h.jarvis.restartState.mockRejectedValue(offline());
    await restartJarvis();
    await vi.advanceTimersByTimeAsync(3 * 60_000);
    expect(lastNotice()).toBe('I could not restart myself. Close me and open Jarvis again.');
    // It can be tried again, and a launcher that is missing is told at once.
    await restartJarvis();
    expect(h.launch).toHaveBeenCalledTimes(2);
    h.notice.mockClear();
    (h.launch.mock.lastCall![2] as () => void)();
    expect(lastNotice()).toBe('I could not restart myself. Close me and open Jarvis again.');
  });
});

describe('while something is under way', () => {
  it('asks, and waits for it when told to', async () => {
    h.jarvis.restartState.mockResolvedValue(state({ busy: [REPLY] }));
    h.jarvis.restart.mockResolvedValue(state({ busy: [REPLY], waiting: true }));
    h.question.mockResolvedValue({ response: 0 });
    await restartJarvis();
    expect(h.question.mock.lastCall![0]).toMatchObject({
      message: 'Jarvis is still working',
      detail: expect.stringContaining(REPLY) as string,
      buttons: ['Restart when finished', 'Restart now', 'Cancel'],
    });
    expect(h.jarvis.restart).toHaveBeenCalledWith('idle');
    expect(lastNotice()).toBe(`Jarvis restarts when this is finished: ${REPLY}`);
  });

  it('restarts now when told to', async () => {
    h.jarvis.restartState.mockResolvedValue(state({ busy: [REPLY] }));
    h.jarvis.restart.mockResolvedValue(state({ restarting: true }));
    h.question.mockResolvedValue({ response: 1 });
    await restartJarvis();
    expect(h.jarvis.restart).toHaveBeenCalledWith('now');
  });

  it('leaves everything as it is on Cancel', async () => {
    h.jarvis.restartState.mockResolvedValue(state({ busy: [REPLY] }));
    h.question.mockResolvedValue({ response: 2 });
    await restartJarvis();
    await vi.advanceTimersByTimeAsync(5000);
    expect(h.jarvis.restart).not.toHaveBeenCalled();
    expect(h.jarvis.cancelRestart).not.toHaveBeenCalled();
    expect(h.notice).not.toHaveBeenCalled();
  });

  it('can still be cancelled while it waits', async () => {
    const waiting = state({ busy: [REPLY], waiting: true });
    h.jarvis.restartState.mockResolvedValue(waiting);
    h.jarvis.cancelRestart.mockResolvedValue(state({ busy: [REPLY] }));
    h.question.mockResolvedValue({ response: 2 });
    await restartJarvis();
    expect(h.jarvis.cancelRestart).toHaveBeenCalledOnce();
    expect(lastNotice()).toBe("Jarvis won't restart now.");
    await vi.advanceTimersByTimeAsync(5000);
    expect(h.launch).not.toHaveBeenCalled();
  });

  it('lets a reply from another model finish before she goes', async () => {
    h.agent.working = true;
    h.jarvis.restartState.mockResolvedValueOnce(state()).mockRejectedValue(offline());
    h.jarvis.restart.mockResolvedValue(state({ waiting: true }));
    h.question.mockResolvedValue({ response: 0 });
    await restartJarvis();
    await vi.advanceTimersByTimeAsync(5000);
    expect(h.launch).not.toHaveBeenCalled();
    h.agent.working = false;
    await vi.advanceTimersByTimeAsync(500);
    expect(h.launch).toHaveBeenCalledOnce();
  });
});

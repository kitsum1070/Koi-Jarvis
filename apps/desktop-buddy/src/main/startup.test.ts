import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({
  running: false,
  url: 'http://127.0.0.1:8000',
  warm: vi.fn(async () => {}),
  mood: vi.fn(),
  notice: vi.fn(),
}));

vi.mock('./context', () => ({
  jarvis: { isRunning: async () => h.running },
  store: { get: () => ({ jarvisUrl: h.url }) },
  warmJarvis: h.warm,
}));
vi.mock('./ui', () => ({ sendMood: h.mood, sendNotice: h.notice }));

/** A fresh launch of Koi, with or without the desktop launcher starting Jarvis too. */
async function launch(withLauncher: boolean, replaces = false) {
  vi.stubEnv('OPENJARVIS_STARTING', withLauncher ? '1' : '');
  vi.stubEnv('OPENJARVIS_REPLACES_KOI', replaces ? '1' : '');
  vi.resetModules();
  return import('./startup');
}

const notices = () => h.notice.mock.calls.map(([n]) => (n as { text: string }).text);
const STARTING = "Jarvis is starting. I'll answer once it's ready.";

beforeEach(() => {
  vi.useFakeTimers();
  h.running = false;
  h.url = 'http://127.0.0.1:8000';
  vi.clearAllMocks();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
});

describe('starting together with Jarvis', () => {
  it('says Jarvis is starting, then that it is ready, and loads the model', async () => {
    const startup = await launch(true);
    startup.pageReady();
    await vi.advanceTimersByTimeAsync(2000);
    expect(notices()).toEqual([STARTING]);
    expect(h.notice.mock.calls[0]![0]).toMatchObject({ sticky: true });
    expect(h.warm).not.toHaveBeenCalled();
    h.running = true;
    await vi.advanceTimersByTimeAsync(500);
    expect(notices()).toEqual([STARTING, startup.JARVIS_READY]);
    expect(h.mood.mock.calls).toEqual([['thinking'], ['happy']]);
    expect(h.warm).toHaveBeenCalledOnce();
  });

  it('holds a message until Jarvis answers, and lets the reply speak for itself', async () => {
    const startup = await launch(true);
    startup.pageReady();
    await vi.advanceTimersByTimeAsync(0);
    let sent = false;
    const { signal } = new AbortController();
    void startup.untilJarvisStarted(signal).then(() => (sent = true));
    await vi.advanceTimersByTimeAsync(3000);
    expect(sent).toBe(false);
    h.running = true;
    await vi.advanceTimersByTimeAsync(500);
    expect(sent).toBe(true);
    expect(notices()).toEqual([STARTING]);
  });

  it('stops waiting when the message is stopped, and still says when Jarvis is ready', async () => {
    const startup = await launch(true);
    startup.pageReady();
    await vi.advanceTimersByTimeAsync(0);
    const stop = new AbortController();
    let waiting = true;
    void startup.untilJarvisStarted(stop.signal).then(() => (waiting = false));
    await vi.advanceTimersByTimeAsync(1000);
    stop.abort();
    await vi.advanceTimersByTimeAsync(0);
    expect(waiting).toBe(false);
    h.running = true;
    await vi.advanceTimersByTimeAsync(500);
    expect(notices()).toEqual([STARTING, startup.JARVIS_READY]);
  });

  it('gives up after four minutes and offers to start Jarvis', async () => {
    const startup = await launch(true);
    startup.pageReady();
    await vi.advanceTimersByTimeAsync(3 * 60_000);
    expect(notices()).toEqual([STARTING]);
    await vi.advanceTimersByTimeAsync(61_000);
    expect(h.notice).toHaveBeenLastCalledWith({
      text: "Jarvis isn't running.",
      error: true,
      action: 'start-jarvis',
    });
    expect(h.mood).toHaveBeenLastCalledWith('sad');
    expect(h.warm).not.toHaveBeenCalled();
  });

  it('stays quiet when Jarvis is already up, or the page loads a second time', async () => {
    h.running = true;
    const startup = await launch(true);
    startup.pageReady();
    await vi.advanceTimersByTimeAsync(1000);
    h.running = false;
    startup.pageReady();
    await vi.advanceTimersByTimeAsync(1000);
    expect(h.notice).not.toHaveBeenCalled();
  });

  it('says that Jarvis is ready after a restart, also when it was back first', async () => {
    h.running = true;
    const startup = await launch(true, true);
    // What she starts later is not part of this restart.
    expect(process.env['OPENJARVIS_REPLACES_KOI']).toBeUndefined();
    startup.pageReady();
    await vi.advanceTimersByTimeAsync(0);
    expect(notices()).toEqual([startup.JARVIS_READY]);
    expect(h.warm).toHaveBeenCalledOnce();
  });

  it('does not wait at all when opened on its own', async () => {
    const startup = await launch(false);
    startup.pageReady();
    await startup.untilJarvisStarted(new AbortController().signal);
    await vi.advanceTimersByTimeAsync(1000);
    expect(h.notice).not.toHaveBeenCalled();
    expect(h.mood).not.toHaveBeenCalled();
  });
});

describe('offlineReply', () => {
  it('offers the start button only for a Jarvis on this PC', async () => {
    const { offlineReply } = await launch(false);
    expect(offlineReply().action).toBe('start-jarvis');
    h.url = 'http://192.168.1.5:8000';
    expect(offlineReply()).toEqual({
      text: "I can't reach Jarvis at http://192.168.1.5:8000.",
      error: true,
      action: undefined,
    });
  });
});

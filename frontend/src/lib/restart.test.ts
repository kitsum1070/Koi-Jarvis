import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { follow, patience, useRestart, type Restart, type RestartState } from './restart';

const state = (change: Partial<RestartState> = {}): RestartState => ({
  instance: 'old', problem: '', busy: [], waiting: false, restarting: false, error: '',
  start_seconds: 10, log: 'server.log', ...change,
});
const BUSY = ['A reply is being written.'];

describe('following a restart', () => {
  const waiting: Restart = { phase: 'waiting', from: state({ waiting: true, busy: BUSY }), since: 0 };
  const gone: Restart = { phase: 'restarting', from: state({ restarting: true }), since: 1000 };

  it('waits while the server waits, with what is still under way', () => {
    expect(follow(waiting, state({ waiting: true, busy: ['Other work.'] }), 5000))
      .toMatchObject({ phase: 'waiting', from: { busy: ['Other work.'] } });
  });

  it('counts the time from when the server goes, not from the request', () => {
    expect(follow(waiting, null, 90_000)).toMatchObject({ phase: 'restarting', since: 90_000 });
  });

  it('is done only when a different server answers', () => {
    expect(follow(gone, state({ restarting: true }), 2000)).toMatchObject({ phase: 'restarting' });
    expect(follow(gone, state({ instance: 'new' }), 2000)).toBe('done');
  });

  it('says so when Jarvis is late, and still notices that it came back', () => {
    expect(follow(gone, null, 1000 + 60_000)).toMatchObject({ phase: 'restarting' });
    const late = follow(gone, null, 1001 + 60_000) as Restart;
    expect(late).toMatchObject({ phase: 'late', from: { log: 'server.log' } });
    expect(follow(late, state({ instance: 'new' }), 500_000)).toBe('done');
  });

  it('stops when the server stays, with the reason if there is one', () => {
    expect(follow(waiting, state(), 0)).toEqual({ stopped: '' });
    expect(follow(waiting, state({ error: 'No room.' }), 0)).toEqual({ stopped: 'No room.' });
  });

  it('is patient with a slow computer, within limits', () => {
    expect([patience(2), patience(40), patience(500)]).toEqual([60_000, 120_000, 240_000]);
  });
});

describe('asking for a restart', () => {
  const fetchMock = vi.fn<(url: string, init: RequestInit) => Promise<Response>>();
  const answers = (...given: (RestartState | null)[]) => {
    for (const answer of given) {
      if (answer) fetchMock.mockResolvedValueOnce(Response.json(answer));
      else fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch'));
    }
  };
  const sent = () => fetchMock.mock.calls.map(([, init]) => [init.method, init.body].filter(Boolean).join(' '));

  beforeEach(() => {
    vi.useFakeTimers();
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
    useRestart.setState({ restart: null, question: null, asking: false, error: '', hidden: false, count: 0 });
  });
  afterEach(() => {
    vi.clearAllTimers();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('restarts at once when nothing is under way, and starts afresh when Jarvis is back', async () => {
    answers(state(), state({ waiting: true }), null, null, state({ instance: 'new' }));
    await useRestart.getState().ask();
    expect(sent()).toEqual(['GET', 'POST {"when":"idle"}']);
    await vi.advanceTimersByTimeAsync(2000);
    expect(useRestart.getState().restart?.phase).toBe('restarting');
    await vi.advanceTimersByTimeAsync(1000);
    expect(useRestart.getState()).toMatchObject({ restart: null, count: 1, error: '' });
    await vi.advanceTimersByTimeAsync(5000);
    expect(fetchMock).toHaveBeenCalledTimes(5);
  });

  it('asks first when something is under way', async () => {
    answers(state({ busy: BUSY }), state({ restarting: true, busy: BUSY }));
    await useRestart.getState().ask();
    expect(useRestart.getState()).toMatchObject({ restart: null, question: { busy: BUSY } });
    await useRestart.getState().go('now');
    expect(sent()).toEqual(['GET', 'POST {"when":"now"}']);
    expect(useRestart.getState()).toMatchObject({ question: null, restart: { phase: 'restarting' } });
  });

  it('changes nothing when the question is closed', async () => {
    answers(state({ busy: BUSY }));
    await useRestart.getState().ask();
    await useRestart.getState().cancel();
    expect(useRestart.getState()).toMatchObject({ question: null, restart: null });
    expect(sent()).toEqual(['GET']);
  });

  it('cancels a restart that waits, unless it is on its way', async () => {
    const restart: Restart = { phase: 'waiting', from: state({ waiting: true, busy: BUSY }), since: 0 };
    useRestart.setState({ restart });
    answers(state({ restarting: true }));
    await useRestart.getState().cancel();
    expect(useRestart.getState().restart?.phase).toBe('restarting');
    useRestart.setState({ restart });
    answers(state());
    await useRestart.getState().cancel();
    expect(useRestart.getState().restart).toBeNull();
  });

  it('gives the reason when Jarvis cannot restart', async () => {
    answers(state({ problem: 'Restart it there.' }));
    await useRestart.getState().ask();
    expect(useRestart.getState()).toMatchObject({ restart: null, error: 'Restart it there.' });

    answers(state());
    fetchMock.mockResolvedValueOnce(Response.json({ detail: 'config.toml has a mistake.' }, { status: 409 }));
    await useRestart.getState().ask();
    expect(useRestart.getState()).toMatchObject({ restart: null, asking: false, error: 'config.toml has a mistake.' });

    fetchMock.mockResolvedValueOnce(Response.json({ detail: 'Not Found' }, { status: 404 }));
    await useRestart.getState().ask();
    expect(useRestart.getState().error).toContain('Quit Jarvis and open it again');

    answers(null);
    await useRestart.getState().ask();
    expect(useRestart.getState().error).toContain('not reachable');
  });

  it('takes up a restart that waits when the page opens, and nothing else', async () => {
    answers(state({ busy: BUSY }));
    await useRestart.getState().resume();
    expect(useRestart.getState().restart).toBeNull();
    answers(state({ waiting: true, busy: BUSY }));
    await useRestart.getState().resume();
    expect(useRestart.getState().restart?.phase).toBe('waiting');
  });
});

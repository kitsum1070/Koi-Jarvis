import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createDictation, type SpeechState } from './dictation';

class FakeRecorder {
  static last: FakeRecorder;
  static fails = false;
  state = 'inactive';
  mimeType = 'audio/webm';
  ondataavailable: ((event: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;

  constructor() {
    if (FakeRecorder.fails) throw new Error('no recorder');
    FakeRecorder.last = this;
  }

  start(): void {
    this.state = 'recording';
  }

  stop(): void {
    this.state = 'inactive';
    queueMicrotask(() => {
      this.ondataavailable?.({ data: new Blob(['speech']) });
      this.onstop?.();
    });
  }
}

function microphone() {
  const track = { stop: vi.fn() };
  return { track, stream: { getTracks: () => [track] } as unknown as MediaStream };
}

let getUserMedia: ReturnType<typeof vi.fn>;
let states: SpeechState[];
const onState = (state: SpeechState) => { states.push(state); };

beforeEach(() => {
  states = [];
  FakeRecorder.fails = false;
  getUserMedia = vi.fn();
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } });
  vi.stubGlobal('MediaRecorder', FakeRecorder);
});

afterEach(() => vi.unstubAllGlobals());

describe('dictation', () => {
  it('records, turns the microphone off and returns the words', async () => {
    const { track, stream } = microphone();
    getUserMedia.mockResolvedValue(stream);
    const transcribe = vi.fn(async (audio: Blob) => ({ text: await audio.text() }));
    const dictation = createDictation(transcribe, onState);

    await dictation.start();
    expect(track.stop).not.toHaveBeenCalled();
    expect(await dictation.stop()).toBe('speech');

    expect(track.stop).toHaveBeenCalled();
    expect(states).toEqual(['recording', 'transcribing', 'idle']);
  });

  it('turns the microphone off and drops the recording when cancelled', async () => {
    const { track, stream } = microphone();
    getUserMedia.mockResolvedValue(stream);
    const transcribe = vi.fn();
    const dictation = createDictation(transcribe, onState);
    await dictation.start();

    dictation.cancel();
    await Promise.resolve();

    expect(track.stop).toHaveBeenCalled();
    expect(FakeRecorder.last.state).toBe('inactive');
    expect(transcribe).not.toHaveBeenCalled();
    expect(states).toEqual(['recording', 'idle']);
    await expect(dictation.stop()).rejects.toThrow('Not recording');
  });

  it('turns the microphone off if permission arrives after cancelling', async () => {
    const { track, stream } = microphone();
    let allow = (_: MediaStream) => {};
    getUserMedia.mockReturnValue(new Promise<MediaStream>((resolve) => { allow = resolve; }));
    const dictation = createDictation(vi.fn(), onState);
    const started = dictation.start();

    dictation.cancel();
    allow(stream);
    await started;

    expect(track.stop).toHaveBeenCalled();
    expect(states).toEqual([]);
  });

  it('stays quiet if permission is refused after cancelling, and reports it otherwise', async () => {
    let refuse = (_: Error) => {};
    getUserMedia.mockReturnValue(new Promise((_, reject) => { refuse = reject; }));
    const dictation = createDictation(vi.fn(), onState);
    const cancelled = dictation.start();
    dictation.cancel();
    refuse(new Error('denied'));
    await expect(cancelled).resolves.toBeUndefined();

    getUserMedia.mockRejectedValue(new Error('denied'));
    await expect(dictation.start()).rejects.toThrow('denied');
  });

  it('asks for the microphone once, however often it is started', async () => {
    const { stream } = microphone();
    getUserMedia.mockResolvedValue(stream);
    const dictation = createDictation(vi.fn(), onState);

    await Promise.all([dictation.start(), dictation.start()]);
    await dictation.start();

    expect(getUserMedia).toHaveBeenCalledTimes(1);
  });

  it('turns the microphone off if recording cannot start', async () => {
    const { track, stream } = microphone();
    getUserMedia.mockResolvedValue(stream);
    FakeRecorder.fails = true;
    const dictation = createDictation(vi.fn(), onState);

    await expect(dictation.start()).rejects.toThrow('no recorder');

    expect(track.stop).toHaveBeenCalled();
    expect(states).toEqual([]);
  });

  it('still returns the words when cancelled while they are being worked out', async () => {
    const { stream } = microphone();
    getUserMedia.mockResolvedValue(stream);
    let finish = (_: { text: string }) => {};
    const dictation = createDictation(() => new Promise((resolve) => { finish = resolve; }), onState);
    await dictation.start();
    const words = dictation.stop();
    await new Promise((resolve) => setTimeout(resolve));

    dictation.cancel();
    finish({ text: 'hello' });

    expect(await words).toBe('hello');
  });

  it('uses what was recorded before the microphone was unplugged', async () => {
    const { stream } = microphone();
    getUserMedia.mockResolvedValue(stream);
    const dictation = createDictation(async (audio) => ({ text: await audio.text() }), onState);
    await dictation.start();
    FakeRecorder.last.stop();
    await new Promise((resolve) => setTimeout(resolve));

    expect(await dictation.stop()).toBe('speech');
  });

  it('goes back to idle when the words cannot be worked out', async () => {
    const { track, stream } = microphone();
    getUserMedia.mockResolvedValue(stream);
    const dictation = createDictation(() => Promise.reject(new Error('offline')), onState);
    await dictation.start();

    await expect(dictation.stop()).rejects.toThrow('offline');

    expect(track.stop).toHaveBeenCalled();
    expect(states.slice(-1)[0]).toBe('idle');
  });
});

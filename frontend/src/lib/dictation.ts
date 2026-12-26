export type SpeechState = 'idle' | 'recording' | 'transcribing';

export interface Dictation {
  /** Asks for the microphone and records. Rejects if it cannot be used. */
  start: () => Promise<void>;
  /** Ends the recording and returns what was said. */
  stop: () => Promise<string>;
  /** Turns the microphone off. A recording that has not been stopped is thrown away. */
  cancel: () => void;
}

interface Recording {
  stream: MediaStream;
  recorder: MediaRecorder;
  chunks: Blob[];
}

function release(stream: MediaStream): void {
  stream.getTracks().forEach((track) => track.stop());
}

export function createDictation(
  transcribe: (audio: Blob) => Promise<{ text: string }>,
  onState: (state: SpeechState) => void,
): Dictation {
  let recording: Recording | null = null;
  // The request for the microphone whose answer is still wanted.
  let asking: object | null = null;

  return {
    async start() {
      if (asking || recording) return;
      const request = {};
      asking = request;
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        if (asking !== request) {
          release(stream);
          return;
        }
        try {
          const recorder = new MediaRecorder(stream);
          const chunks: Blob[] = [];
          recorder.ondataavailable = (event) => {
            if (event.data.size > 0) chunks.push(event.data);
          };
          recorder.start();
          recording = { stream, recorder, chunks };
        } catch (error) {
          release(stream);
          throw error;
        }
        onState('recording');
      } catch (error) {
        if (asking === request) throw error;
      } finally {
        if (asking === request) asking = null;
      }
    },

    async stop() {
      if (!recording) throw new Error('Not recording');
      const { stream, recorder, chunks } = recording;
      recording = null;
      onState('transcribing');
      try {
        // A recorder stops by itself when the microphone is unplugged.
        if (recorder.state !== 'inactive') {
          await new Promise<void>((resolve) => {
            recorder.onstop = () => resolve();
            recorder.stop();
          });
        }
        release(stream);
        const { text } = await transcribe(new Blob(chunks, { type: recorder.mimeType || 'audio/webm' }));
        return text;
      } finally {
        release(stream);
        onState('idle');
      }
    },

    cancel() {
      asking = null;
      if (!recording) return;
      const { stream, recorder } = recording;
      recording = null;
      recorder.ondataavailable = null;
      if (recorder.state !== 'inactive') recorder.stop();
      release(stream);
      onState('idle');
    },
  };
}

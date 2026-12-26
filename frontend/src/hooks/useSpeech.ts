import { useState, useCallback, useEffect } from 'react';
import { transcribeAudio, fetchSpeechHealth } from '../lib/api';
import { createDictation, type SpeechState } from '../lib/dictation';

const SPEECH_RETRY_MS = 3000;

export function useSpeech() {
  const [state, setState] = useState<SpeechState>('idle');
  const [error, setError] = useState<string | null>(null);
  const [available, setAvailable] = useState(false);
  const [dictation] = useState(() => createDictation(transcribeAudio, setState));

  // Leaving the page turns the microphone off and discards an unfinished recording.
  useEffect(() => () => dictation.cancel(), [dictation]);

  // Check if speech backend is available on mount. The server loads speech
  // recognition after it starts, so keep asking while it reports loading.
  useEffect(() => {
    let cancelled = false;
    let retry: ReturnType<typeof setTimeout> | undefined;
    const check = () => {
      fetchSpeechHealth()
        .then((health) => {
          if (cancelled) return;
          setAvailable(health.available);
          if (health.loading) retry = setTimeout(check, SPEECH_RETRY_MS);
        })
        .catch(() => {
          if (!cancelled) setAvailable(false);
        });
    };
    check();
    return () => {
      cancelled = true;
      clearTimeout(retry);
    };
  }, []);

  const startRecording = useCallback(async (): Promise<void> => {
    setError(null);

    if (!navigator.mediaDevices?.getUserMedia) {
      setError('Microphone not supported in this browser');
      return;
    }

    try {
      await dictation.start();
    } catch {
      setError('Microphone access denied');
    }
  }, [dictation]);

  const stopRecording = useCallback(async (): Promise<string> => {
    try {
      return await dictation.stop();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Transcription failed');
      throw err;
    }
  }, [dictation]);

  return {
    state,
    error,
    available,
    startRecording,
    stopRecording,
    isRecording: state === 'recording',
    isTranscribing: state === 'transcribing',
  };
}

export interface SseLine {
  /** Name from the `event:` line just before this data line, if any. */
  event?: string;
  data: string;
}

/**
 * Reads a text/event-stream body and yields each `data:` line as it arrives.
 * An event name applies to the next data line only, and a blank line clears it.
 * Callers decide what `[DONE]` means.
 */
export async function* readSseLines(body: ReadableStream<Uint8Array>): AsyncGenerator<SseLine> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let event: string | undefined;

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() ?? '';

      for (const line of lines) {
        if (line.startsWith('event: ')) {
          event = line.slice(7).trim();
        } else if (line.startsWith('data: ')) {
          const data = line.slice(6);
          const name = event;
          event = undefined;
          yield { event: name, data };
        } else if (line.trim() === '') {
          event = undefined;
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}

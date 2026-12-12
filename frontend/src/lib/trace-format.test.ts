import { describe, expect, it } from 'vitest';
import { formatMs, stepEntries, stepMs, traceMs } from './trace-format';

describe('formatMs', () => {
  it('uses ms under a second and seconds above', () => {
    expect(formatMs(2)).toBe('2 ms');
    expect(formatMs(356.4)).toBe('356 ms');
    expect(formatMs(8612)).toBe('8.6 s');
    expect(formatMs(39691)).toBe('40 s');
  });
});

describe('trace timings', () => {
  it('reads step timings sent in seconds, which used to show as NaNms', () => {
    expect(stepMs({ step_type: 'generate', duration_seconds: 1.25 })).toBe(1250);
    expect(stepMs({ step_type: 'generate', duration_ms: 40 })).toBe(40);
    expect(stepMs({ step_type: 'generate' })).toBe(0);
  });

  it('prefers the trace total and falls back to the sum of its steps', () => {
    const steps = [
      { step_type: 'generate', duration_seconds: 0.5 },
      { step_type: 'tool_call', duration_seconds: 0.25 },
    ];
    expect(traceMs({ id: 'a', query: 'q', created_at: '', steps, duration_ms: 900 })).toBe(900);
    expect(traceMs({ id: 'a', query: 'q', created_at: '', steps })).toBe(750);
  });
});

describe('step details', () => {
  it('shows input, output and metadata when the step has no data field', () => {
    const entries = stepEntries({
      step_type: 'tool_call',
      input: { tool: 'reminder_list' },
      output: { success: true },
      metadata: null,
    });
    expect(entries.map(([k]) => k)).toEqual(['input', 'output']);
  });

  it('keeps the data field when the server sends one', () => {
    expect(stepEntries({ step_type: 'route', data: { model: 'qwen3.5:9b', tool: undefined } })).toEqual([
      ['model', 'qwen3.5:9b'],
    ]);
  });
});

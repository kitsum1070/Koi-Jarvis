/** Trace timings and details as the dashboard shows them. */

export interface TraceStepData {
  model?: string;
  tokens?: number;
  tool?: string;
  input?: string;
  output?: string;
  [key: string]: unknown;
}

/** A step as the server sends it: timings in seconds, details split in three. */
export interface TraceStep {
  step_type: string;
  duration_ms?: number;
  duration_seconds?: number;
  data?: TraceStepData;
  input?: unknown;
  output?: unknown;
  metadata?: unknown;
}

export interface TraceSummary {
  id: string;
  query: string;
  steps: TraceStep[];
  created_at: string;
  duration_ms?: number;
}

export function stepMs(step: TraceStep): number {
  if (typeof step.duration_ms === 'number') return step.duration_ms;
  if (typeof step.duration_seconds === 'number') return step.duration_seconds * 1000;
  return 0;
}

/** "356 ms" under a second, then "8.6 s", and whole seconds from 10 s. */
export function formatMs(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return ms < 10000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms / 1000)} s`;
}

export function traceMs(trace: TraceSummary): number {
  if (typeof trace.duration_ms === 'number') return trace.duration_ms;
  return trace.steps.reduce((sum, s) => sum + stepMs(s), 0);
}

export function stepEntries(step: TraceStep): [string, unknown][] {
  const data = step.data ?? { input: step.input, output: step.output, metadata: step.metadata };
  return Object.entries(data).filter(([, v]) => v != null);
}

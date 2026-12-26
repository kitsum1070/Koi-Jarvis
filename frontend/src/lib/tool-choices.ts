import { apiFetch } from './api';

/** A tool the settings page can switch. */
export interface ToolChoice {
  name: string;
  group: string;
  label: string;
  description: string;
  /** On in config.toml. */
  enabled: boolean;
  /** On when the server started, so in use until it restarts. */
  running: boolean;
  needs_key: boolean;
}
/** A tool that only editing config.toml can change. */
export interface FixedTool { name: string; label: string; reason: string; enabled: boolean }
export interface ToolSelection {
  tools: ToolChoice[];
  fixed: FixedTool[];
  restart_needed: boolean;
  agent_uses_tools: boolean;
}

async function request(init: RequestInit, failure: string): Promise<ToolSelection> {
  let response: Response;
  try {
    response = await apiFetch('/v1/tools/selection', init);
  } catch {
    throw new Error('Jarvis is not reachable. Check that it is running.');
  }
  if (!response.ok) {
    // An older server answers 404 or, for a change, 405.
    if (response.status === 404 || response.status === 405) throw new Error('Restart Jarvis to use this page.');
    const body = await response.json().catch(() => null) as { detail?: unknown } | null;
    throw new Error(typeof body?.detail === 'string' ? body.detail : failure);
  }
  return response.json() as Promise<ToolSelection>;
}

export const fetchToolSelection = () => request({}, 'Could not load the tools. Try again.');

export const switchTool = (name: string, on: boolean) => request({
  method: 'PUT',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ changes: { [name]: on } }),
}, 'Could not save. Try again.');

/** The tools under their group names, both in the server's order. */
export function toolGroups(tools: ToolChoice[]): [string, ToolChoice[]][] {
  const groups = new Map<string, ToolChoice[]>();
  for (const tool of tools) groups.set(tool.group, [...(groups.get(tool.group) ?? []), tool]);
  return [...groups];
}

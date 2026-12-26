import type { AgentChanges } from './api';
import type { FixedTool, ToolChoice, ToolSelection } from './tool-choices';
import { getAgentSchedule, normalizeAgentSchedule, wizardSchedule } from './agent-schedule';

type Config = Record<string, unknown>;

/** What the settings form edits. */
export interface AgentSettingsDraft {
  scheduleType: string;
  scheduleValue: string;
  /** Dollars as typed; empty means no limit. */
  budget: string;
  tools: string[];
}

const positive = (value: unknown): number | undefined => {
  const number = typeof value === 'string' && !value.trim() ? NaN : Number(value);
  return Number.isFinite(number) && number > 0 ? number : undefined;
};

/** The limit in dollars, and whether the server enforces it. Some saved agents hold it under a name the server does not read. */
export function agentBudget(config?: Config | null): { limit?: number; enforced: boolean } {
  const limit = positive(config?.max_cost);
  return limit !== undefined ? { limit, enforced: true } : { limit: positive(config?.budget), enforced: false };
}

function toolEntries(tools: unknown): unknown[] {
  if (typeof tools === 'string') return tools.split(',').map((name) => name.trim()).filter(Boolean);
  return Array.isArray(tools) ? tools : [];
}

function entryName(entry: unknown): string {
  if (typeof entry === 'string') return entry;
  const name = (entry as { function?: { name?: unknown } } | null)?.function?.name;
  return typeof name === 'string' ? name : '';
}

export function agentTools(config?: Config | null): string[] {
  return [...new Set(toolEntries(config?.tools).map(entryName).filter(Boolean))];
}

export function settingsDraft(config?: Config | null): AgentSettingsDraft {
  const saved = getAgentSchedule({ config });
  const schedule = wizardSchedule(saved.type, saved.value);
  return {
    scheduleType: schedule.type,
    scheduleValue: schedule.value,
    budget: agentBudget(config).limit?.toString() ?? '',
    tools: agentTools(config),
  };
}

export function draftProblem(draft: AgentSettingsDraft): string {
  if (draft.scheduleType === 'cron' && !draft.scheduleValue.trim()) return 'Enter a cron expression.';
  if (draft.budget.trim() && positive(draft.budget) === undefined) return 'Enter a budget above 0, or leave it empty.';
  return '';
}

/** What the draft changes in the config it was made from. */
export function settingsChanges(config: Config | null | undefined, draft: AgentSettingsDraft): AgentChanges {
  const before = settingsDraft(config);
  const changes: Config = {};

  if (draft.scheduleType !== before.scheduleType || draft.scheduleValue !== before.scheduleValue) {
    const schedule = normalizeAgentSchedule(draft.scheduleType, draft.scheduleValue);
    changes.schedule_type = schedule.type;
    changes.schedule_value = schedule.value || null;
  }

  const outdated = config?.budget !== undefined;
  if (outdated) changes.budget = null;
  if (outdated || positive(draft.budget) !== positive(before.budget)) changes.max_cost = positive(draft.budget) ?? null;

  return {
    config_changes: changes,
    tools_on: draft.tools.filter((name) => !before.tools.includes(name)),
    tools_off: before.tools.filter((name) => !draft.tools.includes(name)),
  };
}

const OTHER_TOOLS: Record<string, FixedTool> = {
  browser: { name: 'browser', label: 'Web browser', reason: 'Can click and type on websites', enabled: false },
  scan_chunks: { name: 'scan_chunks', label: 'Read through your documents', reason: 'Comes with this kind of agent', enabled: false },
};

/** Splits a template's tools into those a new agent starts with and the names of those it cannot have. */
export function templateTools(
  template: { tools?: unknown; held_back?: unknown },
  selection: ToolSelection | null,
): { tools: string[]; heldBack: string[] } {
  const refused = Array.isArray(template.held_back) ? template.held_back as string[] : [];
  return {
    tools: agentTools({ tools: template.tools }).filter((name) => !refused.includes(name)),
    heldBack: refused.map((name) => toolLabel(name, selection)),
  };
}

export function toolLabel(name: string, selection: ToolSelection | null): string {
  return OTHER_TOOLS[name]?.label
    ?? [...selection?.tools ?? [], ...selection?.fixed ?? []].find((tool) => tool.name === name)?.label
    ?? name;
}

/** Tools the agent has that can be switched off here but not on. */
export function lockedTools(names: string[], tools: ToolChoice[], fixed: FixedTool[]): FixedTool[] {
  return names
    .filter((name) => !tools.some((tool) => tool.name === name))
    .map((name) => fixed.find((tool) => tool.name === name && tool.label !== name)
      ?? OTHER_TOOLS[name]
      ?? { name, label: name, reason: 'Not available here', enabled: false });
}

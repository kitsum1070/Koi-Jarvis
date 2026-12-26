import { describe, expect, it } from 'vitest';
import { agentBudget, draftProblem, lockedTools, settingsChanges, settingsDraft, templateTools } from './agent-settings';

const config = {
  instruction: 'Read the news',
  schedule_type: 'interval',
  schedule_value: '5400',
  max_cost: 2,
  tools: ['think', 'shell_exec'],
};

describe('a template in the New agent form', () => {
  const template = { tools: ['web_search', 'shell_exec', 'browser'], held_back: ['shell_exec', 'browser'] };

  it('starts without the tools that act on their own, and names them', () => {
    const selection = {
      tools: [],
      fixed: [{ name: 'shell_exec', label: 'Run commands', reason: '', enabled: false }],
      restart_needed: false,
      agent_uses_tools: true,
    };
    expect(templateTools(template, selection)).toEqual({ tools: ['web_search'], heldBack: ['Run commands', 'Web browser'] });
    expect(templateTools(template, null).tools).toEqual(['web_search']);
  });

  it('holds nothing back from an agent built from scratch', () => {
    expect(templateTools({}, null)).toEqual({ tools: [], heldBack: [] });
  });
});

describe('agent settings', () => {
  const nothing = { config_changes: {}, tools_on: [], tools_off: [] };

  it('changes nothing when nothing was edited', () => {
    for (const saved of [
      config,
      {},
      { tools: 'think, weather', schedule_type: 'cron', schedule_value: '*/5 * * * *' },
      { tools: [{ type: 'function', function: { name: 'think' } }], schedule_type: 'interval', schedule_value: 90 },
    ]) {
      expect(settingsChanges(saved, settingsDraft(saved))).toEqual(nothing);
    }
  });

  it('saves a new schedule in the form the server runs', () => {
    const draft = settingsDraft(config);
    expect(settingsChanges(config, { ...draft, scheduleType: 'daily', scheduleValue: '0 7 * * *' }))
      .toEqual({ ...nothing, config_changes: { schedule_type: 'cron', schedule_value: '0 7 * * *' } });
    expect(settingsChanges(config, { ...draft, scheduleType: 'manual', scheduleValue: '' }).config_changes)
      .toEqual({ schedule_type: 'manual', schedule_value: null });
  });

  it('puts a budget the server ignored into effect on saving', () => {
    const old = { budget: 5, tools: [] };
    expect(agentBudget(old)).toEqual({ limit: 5, enforced: false });
    expect(settingsChanges(old, settingsDraft(old))).toEqual({ ...nothing, config_changes: { budget: null, max_cost: 5 } });
    expect(agentBudget({ max_cost: 5 })).toEqual({ limit: 5, enforced: true });
  });

  it('removes the limit when the budget is emptied', () => {
    expect(settingsChanges(config, { ...settingsDraft(config), budget: '' }).config_changes).toEqual({ max_cost: null });
    expect(agentBudget({})).toEqual({ limit: undefined, enforced: false });
  });

  it('names only the tools that were switched', () => {
    expect(settingsChanges(config, { ...settingsDraft(config), tools: ['think', 'weather'] }))
      .toEqual({ ...nothing, tools_on: ['weather'], tools_off: ['shell_exec'] });
  });

  it('says what is wrong before saving', () => {
    const draft = settingsDraft(config);
    expect(draftProblem(draft)).toBe('');
    expect(draftProblem({ ...draft, scheduleType: 'cron', scheduleValue: ' ' })).toContain('cron');
    expect(draftProblem({ ...draft, budget: '-1' })).toContain('budget');
    expect(draftProblem({ ...draft, budget: '0' })).toContain('budget');
  });

  it('lists the tools that cannot be switched back on, with the reason', () => {
    const weather = { name: 'weather', group: 'Everyday', label: 'Weather', description: '', enabled: true, running: true, needs_key: false };
    const shell = { name: 'shell_exec', label: 'Shell commands', reason: 'Runs commands or code', enabled: false };
    expect(lockedTools(['weather', 'shell_exec', 'browser', 'gone'], [weather], [shell]).map((tool) => [tool.label, tool.reason])).toEqual([
      ['Shell commands', 'Runs commands or code'],
      ['Web browser', 'Can click and type on websites'],
      ['gone', 'Not available here'],
    ]);
  });
});

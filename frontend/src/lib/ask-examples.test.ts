import { describe, expect, it } from 'vitest';
import { askExamples } from './ask-examples';
import type { ToolSelection } from './tool-choices';

const selection = (names: string[], agent_uses_tools = true): ToolSelection => ({
  tools: names.map((name) => ({ name, group: '', label: '', description: '', enabled: true, running: true, needs_key: false })),
  fixed: [],
  restart_needed: false,
  agent_uses_tools,
});

describe('examples to ask', () => {
  it('leaves out what Jarvis has no tool for', () => {
    const general = askExamples(null);
    expect(general).toHaveLength(3);
    expect(askExamples(selection(['quick_list_add']))).toEqual(['Add milk to my shopping list', ...general]);
    expect(askExamples(selection(['quick_list_add'], false))).toEqual(general);
  });

  it('leaves out a tool that is switched on but waits for a restart', () => {
    const waiting = selection(['weather']);
    waiting.tools[0].running = false;
    expect(askExamples(waiting)).toEqual(askExamples(null));
  });
});

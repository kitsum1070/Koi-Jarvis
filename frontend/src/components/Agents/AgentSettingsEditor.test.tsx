import type { ComponentProps } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import type { ToolSelection } from '../../lib/tool-choices';
import { AgentSettingsForm } from './AgentSettingsEditor';

const selection: ToolSelection = {
  tools: [
    { name: 'weather', group: 'Everyday', label: 'Weather', description: 'The forecast.', enabled: true, running: true, needs_key: false },
    { name: 'think', group: 'Everyday', label: 'Notes to self', description: 'Plans first.', enabled: true, running: true, needs_key: true },
  ],
  fixed: [
    { name: 'shell_exec', label: 'Shell commands', reason: 'Runs commands or code', enabled: false },
    { name: 'file_write', label: 'Write files', reason: 'Changes files', enabled: false },
  ],
  restart_needed: false,
  agent_uses_tools: true,
};

function render(props: Partial<ComponentProps<typeof AgentSettingsForm>> = {}) {
  return renderToStaticMarkup(<AgentSettingsForm
    draft={{ scheduleType: 'daily', scheduleValue: '0 7 * * *', budget: '5', tools: ['weather', 'shell_exec'] }}
    savedTools={['weather', 'shell_exec']}
    spent={1.234}
    selection={selection}
    toolsError=""
    error=""
    saving={false}
    onChange={vi.fn()}
    onSave={vi.fn()}
    onClose={vi.fn()}
    {...props}
  />);
}
const saveButton = (html: string) => html.match(/<button type="submit"[^>]*>/)?.[0] ?? '';

describe('agent settings form', () => {
  it('shows the saved schedule, budget and tools', () => {
    const html = render();
    expect(html).toContain('<option value="7" selected="">7 AM</option>');
    expect(html).toContain('value="5"');
    expect(html).toContain('Used so far: $1.23.');
    expect(html.match(/type="checkbox"[^>]*checked/g)).toHaveLength(2);
    expect(saveButton(html)).not.toContain('disabled=""');
  });

  it('names each tool on its own and links its description', () => {
    const html = render();
    const box = html.match(/<input type="checkbox"[^>]*-weather"[^>]*>/)?.[0] ?? '';
    const text = (attribute: string) => {
      const id = box.match(new RegExp(`${attribute}="([^"]+)"`))?.[1];
      return html.match(new RegExp(`id="${id}"[^>]*>([^<]*)<`))?.[1];
    };
    expect(text('aria-labelledby')).toBe('Weather');
    expect(text('aria-describedby')).toBe('The forecast.');
  });

  it('offers a tool that acts without asking only to an agent that already has it', () => {
    const html = render();
    expect(html).toContain('Can only be switched off here');
    expect(html).toContain('Shell commands');
    expect(html).not.toContain('Write files');
    expect(render({ savedTools: ['weather'] })).not.toContain('Shell commands');
  });

  it('keeps such a tool in the list after it is unticked, so that it can be put back before saving', () => {
    const draft = { scheduleType: 'manual', scheduleValue: '', budget: '', tools: [] };
    expect(render({ draft })).toContain('Shell commands');
  });

  it('blocks saving a budget below 0 and says why', () => {
    const html = render({ draft: { scheduleType: 'manual', scheduleValue: '', budget: '-2', tools: [] } });
    expect(html).toContain('Enter a budget above 0');
    expect(saveButton(html)).toContain('disabled=""');
  });

  it('still allows the schedule and budget to be edited when the tools cannot load', () => {
    const html = render({ selection: null, toolsError: 'Jarvis is not reachable.' });
    expect(html).toContain('Jarvis is not reachable.');
    expect(saveButton(html)).not.toContain('disabled=""');
  });
});

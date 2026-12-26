import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import type { ToolChoice, ToolSelection } from '../../lib/tool-choices';
import { ToolChoicesView } from './ToolChoices';

const weather: ToolChoice = {
  name: 'weather', group: 'Everyday', label: 'Weather', description: 'The forecast.',
  enabled: true, running: true, needs_key: false,
};

function render(change: Partial<ToolSelection> = {}, props: { error?: string; saving?: string } = {}) {
  const selection = {
    tools: [weather],
    fixed: [{ name: 'shell_exec', label: 'Shell commands', reason: 'Runs commands or code', enabled: false }],
    restart_needed: false,
    agent_uses_tools: true,
    ...change,
  };
  return renderToStaticMarkup(
    <ToolChoicesView selection={selection} error="" saving="" onRetry={vi.fn()} onSwitch={vi.fn()} {...props} />,
  );
}
const switches = (html: string) => html.match(/<button[^>]*role="switch"[^>]*>/g) ?? [];

describe('tool choices', () => {
  it('gives each tool a named switch, and none to the config.toml ones', () => {
    const html = render();
    expect(switches(html)).toHaveLength(1);
    expect(switches(html)[0]).toContain('aria-label="Weather"');
    expect(switches(html)[0]).toContain('aria-checked="true"');
    expect(html).toContain('Shell commands');
    expect(html).not.toContain('estart Jarvis to apply');
    expect(html).not.toContain('after a restart');
  });

  it('links each switch to its description', () => {
    const html = render({ tools: [{ ...weather, running: false }] });
    const id = switches(html)[0]?.match(/aria-describedby="([^"]+)"/)?.[1];
    expect(html.split(`<div id="${id}">`)[1] ?? '').toMatch(/^<div[^>]*>The forecast\..*On after a restart/);
  });

  it('says which tools wait for a restart', () => {
    const html = render({
      tools: [{ ...weather, enabled: false }, { ...weather, name: 'lyrics', label: 'Lyrics', running: false }],
      restart_needed: true,
    });
    expect(html).toContain('Restart Jarvis to apply your changes.');
    expect(html).toContain('Off after a restart');
    expect(html).toContain('On after a restart');
  });

  it('shows the new state while it is being saved', () => {
    expect(switches(render({}, { saving: 'weather' }))[0]).toContain('aria-checked="false"');
  });

  it('mentions a missing key only for a tool that is on', () => {
    const note = 'Needs a key before it works';
    expect(render({ tools: [{ ...weather, needs_key: true }] })).toContain(note);
    expect(render({ tools: [{ ...weather, needs_key: true, enabled: false }] })).not.toContain(note);
  });

  it('says when tools have no effect', () => {
    expect(render({ agent_uses_tools: false })).toContain('these have no effect');
  });

  it('keeps the list when a save fails, and offers a retry when loading fails', () => {
    const failed = render({}, { error: 'Could not save.' });
    expect(failed).toMatch(/role="alert"[^>]*>Could not save\./);
    expect(switches(failed)).toHaveLength(1);
    const html = renderToStaticMarkup(
      <ToolChoicesView selection={null} error="Not reachable." saving="" onRetry={vi.fn()} onSwitch={vi.fn()} />,
    );
    expect(html).toContain('Not reachable.');
    expect(html).toContain('Try again');
  });
});

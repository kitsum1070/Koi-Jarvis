import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { describe, expect, it, vi } from 'vitest';

vi.mock('../lib/store', () => ({ useAppStore: vi.fn() }));

import type { ManagedAgent } from '../lib/api';
import { AgentCard, AgentConnections, formatBudget, hasModel, StatusBadge } from './AgentsPage';

describe('agent details', () => {
  it('does not take another size of a model for the one the agent uses', () => {
    const installed = ['qwen3.5:4b', 'gemma4:latest'];
    expect(hasModel(installed, 'qwen3.5:9b')).toBe(false);
    expect(hasModel(installed, 'qwen3.5:4b')).toBe(true);
    expect(hasModel(installed, 'gemma4')).toBe(true);
  });

  it('writes the status in words on a valid background colour', () => {
    const html = renderToStaticMarkup(<StatusBadge status="needs_attention" />);
    expect(html).toContain('needs attention');
    expect(html).toContain('background:color-mix(in srgb, var(--color-warning) 12%, transparent)');
  });

  it('says when a saved budget is not in effect', () => {
    expect(formatBudget({ max_cost: 5 })).toBe('$5.00');
    expect(formatBudget({ budget: 5 })).toContain('$5.00, not in effect');
    expect(formatBudget({})).toBe('Unlimited');
  });
});

describe('where an agent is connected', () => {
  const channel = (channel_type: string) =>
    ({ id: channel_type, agent_id: 'a 1', channel_type, config: {}, session_id: '', routing_mode: 'dedicated' });
  const render = (types: string[], paused = false) => renderToStaticMarkup(
    <MemoryRouter><AgentConnections agentId="a 1" channels={types.map(channel)} paused={paused} /></MemoryRouter>,
  );

  it('names the channels and opens their setup for this agent', () => {
    const html = render(['sendblue', 'telegram', 'other']);
    expect(html).toContain('Answers on iMessage and SMS, Telegram, other');
    expect(html).toContain('href="/data-sources?tab=messaging&amp;agent=a%201"');
    expect(html).toContain('href="/data-sources"');
  });

  it('says that a paused agent does not answer', () => {
    expect(render(['telegram'], true)).toContain('Paused, so it does not answer on Telegram');
  });

  it('offers the setup when nothing is connected', () => {
    const html = render([]);
    expect(html).toContain('No messaging channels');
    expect(html).toContain('Set up messaging');
  });
});

describe('an agent in the list', () => {
  const agent: ManagedAgent = {
    id: 'a1', name: 'News', agent_type: 'simple', config: { schedule_type: 'cron', schedule_value: '0 9 * * *' },
    status: 'idle', summary_memory: '', created_at: 0, updated_at: 0,
  };
  const render = (change: Partial<ManagedAgent> = {}) => renderToStaticMarkup(
    <AgentCard
      agent={{ ...agent, ...change }}
      onClick={vi.fn()} onPause={vi.fn()} onResume={vi.fn()} onRun={vi.fn()} onRecover={vi.fn()}
      onDelete={vi.fn()} onChat={vi.fn()} onEdit={vi.fn()}
    />,
  );

  it('can be paused also after a failed run, and resumed', () => {
    for (const status of ['idle', 'running', 'error', 'needs_attention', 'stalled'] as const) {
      expect(render({ status })).toContain('aria-label="Pause"');
    }
    const paused = render({ status: 'paused' });
    expect(paused).not.toContain('aria-label="Pause"');
    expect(paused).toContain('aria-label="Resume"');
  });

  it('says why an agent does not run on its schedule', () => {
    expect(render()).not.toContain('will not run by itself');
    const html = render({ schedule_problem: 'That schedule is not a valid cron expression.' });
    expect(html).toContain('will not run by itself until you edit its schedule. That schedule is not a valid cron expression.');
  });
});

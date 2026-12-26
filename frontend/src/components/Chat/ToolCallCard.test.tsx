import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { ToolCallInfo } from '../../types';
import { ToolCallCard } from './ToolCallCard';

const call = (status: ToolCallInfo['status']): ToolCallInfo => ({ id: 'a', tool: 'list_add', arguments: '{}', status });

describe('tool card', () => {
  it('says in words how the tool went', () => {
    expect(renderToStaticMarkup(<ToolCallCard toolCall={call('success')} />)).toContain('Done: ');
    expect(renderToStaticMarkup(<ToolCallCard toolCall={call('error')} />)).toContain('Failed: ');
  });

  it('stops spinning once the reply is over', () => {
    const running = renderToStaticMarkup(<ToolCallCard toolCall={call('running')} />);
    expect(running).toContain('animate-spin');
    const ended = renderToStaticMarkup(<ToolCallCard toolCall={call('running')} replyEnded />);
    expect(ended).not.toContain('animate-spin');
    expect(ended).toContain('Result unknown: ');
    expect(renderToStaticMarkup(<ToolCallCard toolCall={call('success')} replyEnded />)).toContain('Done: ');
  });
});

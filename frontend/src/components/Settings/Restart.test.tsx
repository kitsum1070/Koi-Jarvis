import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import type { Restart, RestartState } from '../../lib/restart';
import { RestartQuestion, RestartView } from './Restart';

// A dialog renders into the page itself, which a string has not.
vi.mock('../ui/dialog', () => {
  const Part = ({ children }: { children?: React.ReactNode }) => <div>{children}</div>;
  return {
    Dialog: Part, DialogContent: Part, DialogDescription: Part, DialogFooter: Part, DialogHeader: Part, DialogTitle: Part,
  };
});

const from: RestartState = {
  instance: 'old', problem: '', busy: ['A reply is being written.', 'The agent Reader is running.'],
  waiting: true, restarting: false, error: '', start_seconds: 11, log: 'C:\\logs\\server.log',
};
const show = (phase: Restart['phase'], change: Partial<RestartState> = {}) => renderToStaticMarkup(
  <RestartView restart={{ phase, from: { ...from, ...change }, since: 0 }} working={false}
    onCancel={vi.fn()} onNow={vi.fn()} onHide={vi.fn()} />,
);

describe('a restart on screen', () => {
  it('names what is under way and offers to wait, to restart now or to leave it', () => {
    const html = renderToStaticMarkup(<RestartQuestion state={from} onCancel={vi.fn()} onGo={vi.fn()} />);
    for (const text of [...from.busy, 'Restart when finished', 'Restart now', 'Cancel']) expect(html).toContain(text);
  });

  it('can be cancelled while it waits', () => {
    const html = show('waiting');
    expect(html).toContain('The agent Reader is running.');
    expect(html).toContain('Cancel');
  });

  it('says that Jarvis is restarting, and how long that takes', () => {
    for (const html of [show('restarting'), show('waiting', { busy: [] })]) {
      expect(html).toContain('Jarvis is restarting');
      expect(html).toContain('about 15 seconds');
      expect(html).not.toContain('Cancel');
    }
  });

  it('says what to do when Jarvis does not come back', () => {
    const html = show('late');
    expect(html).toContain('Jarvis has not come back');
    expect(html).toContain('Open Jarvis from its shortcut');
    expect(html).toContain('C:\\logs\\server.log');
  });
});

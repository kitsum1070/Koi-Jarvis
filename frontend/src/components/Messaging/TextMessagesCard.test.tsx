import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import { TextMessagesView } from './TextMessagesCard';

const render = (number: string | null, down = false, open = false) => renderToStaticMarkup(
  <TextMessagesView number={number} down={down} open={open} onToggle={vi.fn()}>setup form</TextMessagesView>,
);

describe('text messages card', () => {
  it('offers setup until a number is connected', () => {
    const html = render(null);
    expect(html).toContain('Set Up');
    expect(html).not.toContain('setup form');
    expect(render(null, false, true)).toContain('setup form');
  });

  it('shows the number to text, and says when it is not connected', () => {
    expect(render('+15550000000')).toContain('Active: text +15550000000 to chat');
    expect(render('+15550000000', true)).toContain('Not connected (+15550000000)');
  });

  it('says it is paused with its agent', () => {
    const html = renderToStaticMarkup(<TextMessagesView number="+15550000000" down={false} paused open={false} onToggle={vi.fn()} />);
    expect(html).toContain('Paused with its agent');
    expect(html).not.toContain('Active');
  });
});

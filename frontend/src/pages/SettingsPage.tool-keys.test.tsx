import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

describe('settings keys', () => {
  it('lets the web search key be saved through the server', async () => {
    vi.stubGlobal('localStorage', { getItem: () => null });
    const { SettingsPage } = await import('./SettingsPage');
    const html = renderToStaticMarkup(<SettingsPage />);

    const tavilyKeyInput = html.match(/<input[^>]*placeholder="tvly-..."[^>]*>/)?.[0];
    expect(tavilyKeyInput).toBeDefined();
    expect(tavilyKeyInput).not.toContain('disabled');
    expect(html).not.toContain('Atlas Cloud');
    vi.unstubAllGlobals();
  });
});

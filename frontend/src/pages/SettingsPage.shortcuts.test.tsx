import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

vi.mock('../lib/store', () => ({ useAppStore: vi.fn() }));

import { PageShortcutsSwitch } from './SettingsPage';

describe('single-key shortcuts setting', () => {
  it('is a named switch that reports its state', () => {
    const on = renderToStaticMarkup(<PageShortcutsSwitch enabled onToggle={vi.fn()} />);
    const off = renderToStaticMarkup(<PageShortcutsSwitch enabled={false} onToggle={vi.fn()} />);

    expect(on).toContain('role="switch"');
    expect(on).toContain('aria-checked="true"');
    expect(on).toContain('aria-label="Single-key shortcuts"');
    expect(off).toContain('aria-checked="false"');
  });
});

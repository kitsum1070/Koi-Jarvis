import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { describe, expect, it } from 'vitest';
import { SettingsPage } from './SettingsPage';

function renderSection(section: string) {
  return renderToStaticMarkup(
    <MemoryRouter initialEntries={[`/settings?section=${section}`]}>
      <SettingsPage />
    </MemoryRouter>,
  );
}

function sectionIsVisible(html: string, title: string) {
  const wrapper = html.match(new RegExp(
    `<div[^>]*class="jarvis-settings-section"[^>]*><section[^>]*aria-label="${title}"`,
  ))?.[0];
  expect(wrapper).toBeDefined();
  return !wrapper?.includes('hidden');
}

describe('settings section navigation', () => {
  it('groups reply tuning with the assistant and keeps connections separate', () => {
    const html = renderSection('assistant');
    expect(sectionIsVisible(html, 'Models')).toBe(true);
    expect(sectionIsVisible(html, 'Reply tuning')).toBe(true);
    expect(sectionIsVisible(html, 'Connection')).toBe(false);
  });

  it('keeps existing Advanced links pointed at the connection settings', () => {
    const html = renderSection('advanced');
    expect(sectionIsVisible(html, 'Connection')).toBe(true);
    expect(sectionIsVisible(html, 'Tools')).toBe(true);
    expect(sectionIsVisible(html, 'Reply tuning')).toBe(false);
    const currentButton = html.match(/<button[^>]*aria-current="page"[^>]*>.*?<\/button>/)?.[0];
    expect(currentButton).toContain('<span>Connections and tools</span>');
  });

  it('shows the tools page only when it is open, and says where it is saved', () => {
    expect(renderSection('tools')).toContain('Loading tools...');
    expect(renderSection('tools')).toContain('<p>Saved on the Jarvis server</p>');
    expect(renderSection('assistant')).not.toContain('Loading tools...');
    expect(renderSection('assistant')).toContain('<p>Saved in this browser</p>');
  });

  it('opens the memories page from its own section', () => {
    expect(renderSection('memories')).toContain('Loading memories...');
    expect(renderSection('memories')).toContain('<p>Saved on the Jarvis server</p>');
    expect(renderSection('assistant')).not.toContain('Loading memories...');
  });

  it('opens About independently and falls back to Assistant for unknown sections', () => {
    expect(sectionIsVisible(renderSection('about'), 'Koi-Jarvis')).toBe(true);
    expect(sectionIsVisible(renderSection('unknown'), 'Models')).toBe(true);
  });
});

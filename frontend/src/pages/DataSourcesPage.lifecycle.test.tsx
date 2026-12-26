import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

vi.mock('../lib/store', () => ({ useAppStore: vi.fn() }));

import { addableSources, ConnectProgress, hasSignIn, IndexResult, KeptApartFiles, ReconnectForm, SyncStatusDisplay, uploadResult } from './DataSourcesPage';
import { SOURCE_CATALOG, type OAuthSetupInfo, type SyncStatus } from '../types/connectors';

const baseStatus: SyncStatus = {
  state: 'idle',
  items_synced: 0,
  items_total: 0,
  last_sync: null,
  error: null,
};

function renderStatus(sync: SyncStatus, disabled = false): string {
  return renderToStaticMarkup(
    <SyncStatusDisplay
      chunks={0}
      sync={sync}
      unitLabel="items"
      connectorId="obsidian"
      disabled={disabled}
      onSyncTriggered={vi.fn()}
    />,
  );
}

describe('connector lifecycle status', () => {
  it('renders pending cleanup without a competing sync action', () => {
    const html = renderStatus({ ...baseStatus, state: 'stopping' });

    expect(html).toContain('Disconnect pending');
    expect(html).toContain('cleaned up before this source disconnects');
    expect(html).not.toContain('<button');
  });

  it('disables sync while another connector lifecycle action is active', () => {
    const html = renderStatus(baseStatus, true);

    expect(html).toContain('Sync now');
    expect(html).toMatch(/<button[^>]*disabled/);
  });

  it('asks for a new sign-in instead of a retry when the old one expired', () => {
    const html = renderStatus({ ...baseStatus, error: 'Sign in again.', needs_sign_in: true });

    expect(html).toContain('Sign in again.');
    expect(html).not.toContain('Retry sync');
    expect(renderStatus({ ...baseStatus, error: 'Connection timed out.' })).toContain('Retry sync');
  });
});

describe('sources that can be added', () => {
  it('leaves out the connected ones and those this computer cannot use', () => {
    const source = (connector_id: string, connected: boolean, available: boolean) =>
      ({ connector_id, display_name: connector_id, connected, chunks: 0, auth_type: 'local', available });

    const listed = addableSources([
      source('hackernews', false, true),
      source('imessage', false, false),
      source('apple_notes', true, false),
    ]);

    expect(listed.map((c) => c.connector_id)).toEqual(['hackernews']);
  });
});

describe('the Outlook entry', () => {
  it('asks for what the server signs in with', () => {
    const outlook = SOURCE_CATALOG.find((s) => s.connector_id === 'outlook');

    expect(outlook?.inputFields?.map((field) => field.placeholder)).toEqual(['you@outlook.com', 'App password']);
    expect(JSON.stringify(outlook)).not.toContain('Azure');
  });
});

describe('reconnecting a source', () => {
  const google: OAuthSetupInfo = { provider: 'google', setup_url: '', setup_hint: '', has_credentials: true };
  const render = (connectorId: string, authType: string, setup: OAuthSetupInfo | null) =>
    renderToStaticMarkup(
      <ReconnectForm
        connectorId={connectorId}
        displayName={connectorId}
        authType={authType}
        setup={setup}
        loading={false}
        onConnect={vi.fn()}
        onSignIn={vi.fn()}
      />,
    );

  it('goes straight to the provider when the app credentials are saved', () => {
    const html = render('gdrive', 'oauth', google);
    expect(html).toContain('Sign in with Google');
    expect(html).not.toContain('<input');
  });

  it('asks for a new password or token where there is no provider sign-in', () => {
    expect(render('gmail_imap', 'oauth', null)).toMatch(/type="password"/);
    expect(render('notion', 'oauth', null)).toContain('STEP 1');
    expect(render('github_notifications', 'token', null)).toMatch(/type="password"/);
  });

  it('is only offered for sources that have a sign-in', () => {
    expect(hasSignIn('oauth')).toBe(true);
    expect(hasSignIn('token')).toBe(true);
    expect(hasSignIn('filesystem')).toBe(false);
    expect(hasSignIn('local')).toBe(false);
  });
});

describe('waiting for a source to connect', () => {
  it('can be cancelled only while a sign-in window is open', () => {
    expect(renderToStaticMarkup(<ConnectProgress stage="Waiting" onCancel={vi.fn()} />)).toContain('Cancel sign-in');
    expect(renderToStaticMarkup(<ConnectProgress stage="Syncing data..." />)).not.toContain('<button');
  });
});

describe('indexing a folder', () => {
  it('lists the files that were skipped, with the reason', () => {
    const html = renderToStaticMarkup(
      <IndexResult entries={12} skipped={[{ file: 'bills/may.pdf', reason: 'It has no text. It may be a scan' }]} />,
    );
    expect(html).toContain('Indexed 12 entries');
    expect(html).toContain('1 file was skipped');
    expect(html).toContain('bills/may.pdf: It has no text');
  });

  it('says when a file with a name used before is kept beside the other', () => {
    const html = renderToStaticMarkup(<KeptApartFiles files={[{ file: 'notes.docx', title: 'notes (2).docx' }]} />);
    expect(html).toContain('a different notes.docx');
    expect(html).toContain('called notes (2).docx');
    expect(html).not.toContain('<button');
    expect(renderToStaticMarkup(<KeptApartFiles files={[]} />)).toBe('');
  });

  it('offers to delete each earlier file, and deletes none by itself', () => {
    const html = renderToStaticMarkup(<KeptApartFiles files={[{
      file: 'bill.pdf', title: 'bill (3).pdf', id: 'new',
      earlier: [{ id: 'b', title: 'bill (2).pdf', added: 1797984000 }, { id: 'a', title: 'bill.pdf', added: 1795392000 }],
    }]} />);
    expect(html).toContain('you can delete the earlier one');
    expect(html.match(/<button/g)).toHaveLength(2);
    expect(html).toMatch(/Delete bill \(2\)\.pdf, added [^<]*2026/);
    expect(html.indexOf('Delete bill (2).pdf')).toBeLessThan(html.indexOf('Delete bill.pdf'));
  });

  it('says what an upload added and what was there already', () => {
    expect(uploadResult(2, [])).toBe('Added 2 files');
    expect(uploadResult(1, ['plan.docx'])).toBe('Added 1 file. plan.docx is already there with the same text.');
    expect(uploadResult(0, ['a.txt', 'b.txt'])).toBe('a.txt, b.txt are already there with the same text.');
    expect(uploadResult(0, [])).toBe('Nothing to add');
  });

  it('does not call an empty result a success', () => {
    const html = renderToStaticMarkup(<IndexResult entries={0} skipped={[]} />);
    expect(html).toContain('Nothing was indexed');
    expect(html).not.toContain('skipped');
  });
});
